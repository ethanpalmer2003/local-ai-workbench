"""Bounded Gemma + selected standalone ASR + Kobold's embedded Whisper + Lite integration smoke on temporary ports."""

import argparse
import base64
import contextlib
import json
import os
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.asr.corpus import prepare_corpus
from scripts.benchmarks.asr.metrics import word_errors
from scripts.benchmarks.asr.requests import multipart
from scripts.benchmarks.shared import reporting
from scripts.benchmarks.shared.reporting import report_run
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers.asr import selector as transcription
from scripts.launchers.asr import whispercpp as whisper
from scripts.launchers.asr.llamacpp import qwen3_asr as qwen_asr
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.shared.execution_context import require_native_execution
from scripts.shared.wait import http_ready, wait_ready
from scripts.tests.shared.paths import CasePaths, RunPaths


def request(url: str, payload: bytes | None = None, content_type: str = "application/json") -> Any:
    if payload is None:
        response = requests.get(url, timeout=60)
    else:
        response = requests.post(url, data=payload, headers={"Content-Type": content_type}, timeout=60)
    response.raise_for_status()
    return response.json()


def _require_free_sessions() -> None:
    import psutil

    if launch_util.llama_server_running():
        raise RuntimeError("Existing llama.cpp session retained; isolated integration check needs free runtimes")
    names = {
        "koboldcpp-nocuda.exe",
        "koboldcpp.exe",
        "koboldcpp-launcher.exe",
        "whisper-server.exe",
        "llama-server.exe",
        "audiocpp_server.exe",
        "sd-server.exe",
    }
    active = [p.info for p in psutil.process_iter(["pid", "name"]) if (p.info["name"] or "").lower() in names]
    occupied = [port for port in (18885, 18886, 18887) if launch_util.port_listening(port)]
    if active or occupied:
        raise RuntimeError(f"Existing native sessions/occupied test ports; nothing was stopped: {active}, {occupied}")


def _start_services(
    commands: dict[str, list[str]], run: RunPaths, env: dict[str, str], stack: contextlib.ExitStack, deadline: float
) -> list[subprocess.Popen[Any]]:
    processes: list[subprocess.Popen[Any]] = []
    for name, command in commands.items():
        log = stack.enter_context((run.logs / f"{name}.log").open("wb"))
        process = subprocess.Popen(command, cwd=project_cfg.BASE_DIR, env=env, stdout=log, stderr=subprocess.STDOUT)
        processes.append(process)
        launch_util.assign_process_to_job(process.pid)
        health = (
            transcription.backend(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine).url() + "/health"
            if name == "asr"
            else "http://127.0.0.1:18885/api/extra/version"
        )
        wait_ready(
            lambda health=health: http_ready(health, strict=True),
            max(0.0, deadline - time.monotonic()),
            label=f"{name} (logs: {run.logs})",
            process=process,
            interval=0.2,
        )
    return processes


def _await_lite(lite: str, deadline: float) -> None:
    wait_ready(
        lambda: http_ready(lite + "/health", strict=True),
        max(0.0, deadline - time.monotonic()),
        label="Lite proxy",
        interval=0.1,
    )


def _transcribe(lite: str, clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    transcripts: list[dict[str, Any]] = []
    for index, clip in enumerate(clips[:2]):
        audio = Path(clip["file"]).read_bytes()
        if index == 0:
            body = json.dumps({"audio_data": base64.b64encode(audio).decode(), "langcode": "en"}).encode()
            path, content_type = "/api/extra/transcribe", "application/json"
        else:
            body, content_type = multipart(audio)
            path = "/v1/audio/transcriptions"
        result = request(lite + path, body, content_type)
        accuracy = word_errors(clip["reference"], result["text"])
        assert result["text"].strip() and accuracy["wer"] < 0.1
        transcripts.append({"path": path, "text": result["text"], **accuracy})
        print(f"[OK] {path}: {result['text']}", flush=True)
    return transcripts


def _transcribe_embedded(native: str, clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Kobold's own Whisper on the same corpus, graded the same way. Its server already runs."""
    transcripts: list[dict[str, Any]] = []
    for clip in clips[:2]:
        body = json.dumps(
            {"audio_data": base64.b64encode(Path(clip["file"]).read_bytes()).decode(), "langcode": "en"}
        ).encode()
        result = request(native + "/api/extra/transcribe", body)
        accuracy = word_errors(clip["reference"], result["text"])
        assert result["text"].strip() and accuracy["wer"] < 0.1
        transcripts.append({"path": "embedded", "text": result["text"], **accuracy})
        print(f"[OK] embedded: {result['text']}", flush=True)
    return transcripts


def _chat(lite: str, transcripts: list[dict[str, Any]]) -> Any:
    return request(
        lite + "/v1/chat/completions",
        json.dumps(
            {
                "model": "gemma",
                "messages": [
                    {
                        "role": "user",
                        "content": "Practice English with me. Give one short friendly reply to: "
                        + str(transcripts[0]["text"]),
                    }
                ],
                "max_tokens": 48,
                "temperature": 0,
            }
        ).encode(),
    )


def _stop_services(
    servers: list[ThreadingHTTPServer], thread: threading.Thread | None, processes: list[subprocess.Popen[Any]]
) -> None:
    for server in servers:
        server.shutdown()
    if thread:
        thread.join(timeout=5)
    for process in reversed(processes):
        if process.poll() is None:
            launch_util.kill_process_tree(process.pid)
        process.wait(timeout=15)


def main() -> None:
    """the whisper path grades Kobold's own engine on clips it already serves, so no arm is spent loading it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcription-engine", choices=("whisper-vulkan", "qwen3-asr"), default="whisper-vulkan")
    parser.add_argument("--repeats", type=int, choices=range(1, 4), default=1, help="measured transcription passes")
    args = parser.parse_args()
    context = dict(require_native_execution("Language-practice ASR integration"))
    _require_free_sessions()
    speech_cfg.KOBOLDCPP_SERVICE.model = "llamacpp/gemma-4-E4B-it-IQ4_XS"
    speech_cfg.KOBOLDCPP_SERVICE.transcription_engine = profile_cfg.AsrStartupEngine(args.transcription_engine)
    speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_host, speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port = "127.0.0.1", 18886
    speech_cfg.KOBOLDCPP_KCPPS_ARGS.update(port=18885, port_param=18885)
    speech_cfg.WHISPERCPP_ASR.port = 18887
    speech_cfg.QWEN3_ASR.port = 18887
    run = CasePaths(__file__).new_run()
    print(f"[OUTPUT] {run.root}", flush=True)
    embedded_whisper = args.transcription_engine == "whisper-vulkan"
    commands = {
        "asr": transcription.backend(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine).command(),
        "kobold": kobold.server_command("shared", embedded_whisper=embedded_whisper),
    }
    settings = {
        "execution_context": context,
        "commands": commands,
        "transcription_engine": args.transcription_engine,
        "asr_model": str(transcription.model(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine)),
        "embedded_whisper": embedded_whisper,
    }
    base_cfg.LAUNCH.temp_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TEMP": str(base_cfg.LAUNCH.temp_dir), "TMP": str(base_cfg.LAUNCH.temp_dir)}
    processes: list[subprocess.Popen[Any]] = []
    servers: list[ThreadingHTTPServer] = []
    thread: threading.Thread | None = None
    deadline = time.monotonic() + 180
    with report_run(run, "asr/shared/language_practice_whisper", "audio", settings=settings) as report:
        clips = prepare_corpus(run, None)
        with contextlib.ExitStack() as stack:
            try:
                processes.extend(_start_services(commands, run, env, stack, deadline))
                thread = threading.Thread(
                    target=kobold_lite.run_proxy, kwargs={"on_server": servers.append}, daemon=True
                )
                thread.start()
                lite = "http://127.0.0.1:18886"
                _await_lite(lite, deadline)
                reporting.record_inputs(
                    report,
                    frameworks=(
                        "llamacpp" if args.transcription_engine == "qwen3-asr" else "asr/whispercpp",
                        "koboldcpp",
                    ),
                    models={
                        "asr": transcription.model(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine),
                        "chat": speech_cfg.GEMMA_AUDIO_ASR.model,
                    },
                )
                native_caps = request("http://127.0.0.1:18885/api/extra/version")
                proxy_caps = request(lite + "/api/extra/version")
                assert native_caps["transcribe"] is embedded_whisper and proxy_caps["transcribe"] is True
                page = requests.get(lite, timeout=30)
                page.raise_for_status()
                html = page.text
                assert "kobold_streaming.js" in html
                transcripts = [row for _pass in range(args.repeats) for row in _transcribe(lite, clips)]
                embedded = _transcribe_embedded("http://127.0.0.1:18885", clips) if embedded_whisper else []
                reply = _chat(lite, transcripts)
                assert reply["choices"][0]["message"]["content"].strip()
                assert (
                    qwen_asr.matching_server()
                    if args.transcription_engine == "qwen3-asr"
                    else whisper.matching_server()
                )
                report.results.append(
                    {
                        "status": "completed",
                        "native_capabilities": native_caps,
                        "proxy_capabilities": proxy_caps,
                        "transcripts": transcripts,
                        "embedded_transcripts": embedded,
                        "reply": reply,
                    }
                )
            finally:
                _stop_services(servers, thread, processes)
        report.results.append(
            {"cleanup_ports_clear": all(not launch_util.port_listening(port) for port in (18885, 18886, 18887))}
        )
    print(f"[OK] {args.transcription_engine} -> Lite -> Gemma; task-owned services stopped", flush=True)


if __name__ == "__main__":
    main()
