"""Resident ASR comparison using the domain-neutral benchmark lifecycle."""

import argparse
import functools
import hashlib
import json
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.shared import provenance
from scripts.benchmarks.shared.benchmark import BENCHMARK_SECONDS, summarize_requests
from scripts.benchmarks.shared.paths import BenchmarkPaths, RunPaths
from scripts.benchmarks.shared.resident_http import ResidentHttp
from scripts.benchmarks.speech.asr.corpus import prepare_corpus
from scripts.benchmarks.speech.asr.coverage import coverage
from scripts.benchmarks.speech.asr.metrics import unicode_errors
from scripts.benchmarks.speech.asr.requests import multipart
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.launchers.runtime import gpu_memory
from scripts.launchers.runtime.resources import monitor_process
from scripts.launchers.shared.services import framework_identity
from scripts.launchers.shared.services.vram_estimate import record_vram_measurement
from scripts.launchers.speech.asr.llamacpp import gemma_audio
from scripts.launchers.speech.asr.llamacpp.qwen3_asr import clean_transcript as clean_qwen_transcript
from scripts.launchers.speech.asr.shared.file_cli import environment
from scripts.launchers.speech.asr.shared.requests import parse
from scripts.launchers.speech.asr.shared.resident_profiles import audio_config, clean_transcript, profiles
from scripts.shared import consent
from scripts.shared.execution_context import require_native_execution


def _file_sha256(path: Path) -> str:
    """Return the SHA-256 digest of a model or projector file."""
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _component(name: str) -> str:
    """The installed component that owns one resident engine's files."""
    for prefix, key in (
        ("audiocpp-", "speech/both/audiocpp"),
        ("parakeetcpp-", "speech/asr/parakeetcpp"),
        ("whispercpp-", "speech/asr/whispercpp"),
        ("llamacpp-", "llamacpp"),
        ("nemo-", "speech/asr/nemo-speechcpp"),
        ("speechcpp", "speech/asr/speechcpp"),
    ):
        if name.startswith(prefix):
            return key
    raise ValueError(f"Unknown resident ASR engine: {name}")


def _clip_audio(clip: dict[str, Any]) -> bytes:
    """Read the saved audio bytes of one prepared corpus clip."""
    return Path(clip["file"]).read_bytes()


def _request_payloads(name: str, clips: list[dict[str, Any]]) -> tuple[str, list[tuple[bytes, str]]]:
    """Return the transcription endpoint and the per-clip payloads for one resident engine."""
    payloads: list[tuple[bytes, str]] = [
        multipart(
            _clip_audio(clip),
            language=clip.get("language", "en"),
            model="benchmark-asr" if name.startswith("audiocpp-") else None,
        )
        for clip in clips
    ]
    endpoint = "/inference" if name == "whispercpp-vulkan-fa" else "/v1/audio/transcriptions"
    if name == "llamacpp-gemma-audio":
        endpoint = "/v1/chat/completions"
        payloads = [(gemma_audio.chat_request(parse(body, kind)), "application/json") for body, kind in payloads]
    return endpoint, payloads


def _collect_samples(timer, infer, clips, repetitions, result) -> None:
    """Measure every clip for each repetition and append the rows to the run result."""
    for repetition in range(repetitions):
        for index, clip in enumerate(clips):
            text, timing = timer.measure(lambda index=index: infer(index))
            result["samples"].append(
                {
                    **timing,
                    "clip": clip["id"],
                    "text": text,
                    "repetition": repetition,
                    "rtf": timing["request_seconds"] / clip["duration_seconds"],
                    **unicode_errors(clip["reference"], text),
                }
            )


def _infer(server, endpoint, payloads, index, deadline, name):
    """One timed request inside the whole-run budget."""
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Whole-run budget exhausted")
    server.timeout = min(60, remaining)
    body, content_type = payloads[index]
    try:
        value = server.post(endpoint, body, content_type)
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else "unknown"
        detail = error.response.text[:8192] if error.response is not None else ""
        raise RuntimeError(f"HTTP {status}: {detail}") from error
    if name == "llamacpp-gemma-audio":
        choice = value["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ValueError("Gemma output truncated")
        value = {"text": choice["message"]["content"]}
    elif name == "llamacpp-qwen-1.7b":
        value["text"] = clean_qwen_transcript(value.get("text", ""))
    if not isinstance(value.get("text"), str) or not value["text"].strip():
        raise ValueError("ASR returned no transcript")
    return clean_transcript(name, value["text"])


def _engine_command(name, command, run):
    if not name.startswith("audiocpp-"):
        return command
    config = run.temp / f"{name}.json"
    config.write_text(json.dumps(audio_config(name)), encoding="utf-8")
    return [part.replace("{config}", str(config)) for part in command]


def _vram_peaks(resources: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summarize process VRAM peaks by load, warmup and resident-request stages."""
    if not resources:
        return None
    gpu = resources.get("gpu")
    if not isinstance(gpu, dict):
        return None
    stages = gpu.get("stage_peaks")
    if not isinstance(stages, dict):
        return None

    def peak(names: tuple[str, ...]) -> float | None:
        values: list[float] = []
        for name in names:
            stage = stages.get(name)
            if isinstance(stage, dict):
                value = stage.get("process_used_mb")
                if isinstance(value, (int, float)):
                    values.append(float(value))
        return max(values) if values else None

    return {
        "load_peak_mb": peak(("startup", "warmup")),
        "request_peak_mb": peak(("resident_request",)),
        "process_peak_mb": gpu.get("peak_process_used_mb"),
        "adapter_peak_mb": gpu.get("peak_total_used_mb"),
        "samples": gpu.get("samples"),
    }


def _run_engine(name, command, clips, samples, run, port, deadline, resources, result) -> None:
    command = _engine_command(name, command, run)
    result["command"] = command
    monitors = ExitStack()
    phase = ["startup"]
    gpu_monitors: list[gpu_memory.GpuMemoryMonitor] = []

    def start_resources(process) -> None:
        if not resources:
            return

        def factory(pid: int, log: Path) -> gpu_memory.GpuMemoryMonitor:
            monitor = gpu_memory.GpuMemoryMonitor(pid, log, fast_process=True)
            monitor.stage = "startup"
            gpu_monitors.append(monitor)
            return monitor

        result["resources"] = monitors.enter_context(
            monitor_process(
                process,
                run.logs / f"{name}-vram.jsonl",
                seconds=max(1, deadline - time.monotonic()),
                phase=lambda: phase[0],
                monitor_factory=factory,
            )
        )

    server = ResidentHttp(
        command,
        port,
        run.logs / f"{name}.log",
        model_identity=result["model_sha256"],
        env=environment(ASR_FILE_PROFILES[name]) if name in ASR_FILE_PROFILES else None,
        readiness="/health",
        on_spawn=start_resources,
    )
    try:
        with server.lifecycle as timer, monitors:
            server.timeout = min(60, max(0.1, deadline - time.monotonic()))
            timer.prepare(server.start, combined=not name.startswith("audiocpp-"))
            phase[0] = "warmup"
            if gpu_monitors:
                gpu_monitors[0].stage = "warmup"
            endpoint, payloads = _request_payloads(name, clips)
            infer = functools.partial(_infer, server, endpoint, payloads, deadline=deadline, name=name)
            timer.warmup(lambda: infer(0), includes_model_load=True)
            phase[0] = "resident_request"
            if gpu_monitors:
                gpu_monitors[0].stage = "resident_request"
            _collect_samples(timer, infer, clips, samples, result)
            result["status"] = "completed"
    except Exception as error:
        result.update(status="failed", error=str(error))
    result["vram"] = _vram_peaks(result.get("resources"))
    result["benchmark"] = server.lifecycle.record()
    result["summary"] = summarize_requests(result["samples"])


def _framework_name(name: str) -> str:
    for prefix, framework in (
        ("audiocpp-", "audiocpp"),
        ("llamacpp-", "llamacpp"),
        ("parakeetcpp-", "parakeetcpp"),
        ("whispercpp-", "whispercpp"),
        ("nemo-", "nemo-speechcpp"),
        ("speechcpp", "speechcpp"),
    ):
        if name.startswith(prefix):
            return framework
    return ""


def _record_vram(name: str, model: Path, result: dict[str, Any], run: RunPaths, context: dict[str, Any]) -> None:
    vram = result.get("vram")
    resources = result.get("resources")
    if result.get("status") != "completed" or not isinstance(vram, dict) or not isinstance(resources, dict):
        return
    model_id = model_cfg.label_for_path(model)
    framework = _framework_name(name)
    if model_id is None or not framework:
        return
    gpu = resources.get("gpu")
    record_vram_measurement(
        model_id,
        framework,
        "asr",
        gpu if isinstance(gpu, dict) else None,
        load_peak_mb=vram.get("load_peak_mb"),
        request_peak_mb=vram.get("request_peak_mb"),
        process_peak_mb=vram.get("process_peak_mb"),
        adapter_peak_mb=vram.get("adapter_peak_mb"),
        source=str(run.root / "artifacts" / "report.json"),
        source_kind="asr_resident_compare",
        execution_context=context,
        framework_version=framework_identity.framework_version(framework) or "",
    )


def _run_engine_result(
    name: str,
    command: list[str],
    model: Path,
    clips: list[dict[str, Any]],
    samples: int,
    run: RunPaths,
    port: int,
    deadline: float,
    resources: bool = False,
    execution_context: dict[str, Any] | None = None,
):
    digest = _file_sha256(model)
    result: dict[str, Any] = {
        "engine": name,
        "command": command,
        "model": str(model),
        "model_sha256": digest,
        "status": "running",
        "samples": [],
    }
    if "--mmproj" in command:
        projector = Path(command[command.index("--mmproj") + 1])
        result["projector"] = {"file": str(projector), "sha256": _file_sha256(projector)}
    _run_engine(name, command, clips, samples, run, port, deadline, resources, result)
    _record_vram(name, model, result, run, {} if execution_context is None else execution_context)
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", help="Opt in to native inference")
    parser.add_argument("--engines", nargs="+", help="Default: every configured resident adapter")
    parser.add_argument("--group", choices=["leaderboard-high-ranking"])
    parser.add_argument("--resources", action="store_true", help="Sample owned server CPU/RAM/GPU after readiness")
    parser.add_argument(
        "--language", help="Explicit corpus language for every engine. Omit to keep the manifest language."
    )
    parser.add_argument("--repeats", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--clips", type=int, choices=range(1, 21), default=2)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--port", type=int, default=18941)
    parser.add_argument("--budget", type=int, choices=range(1, 241), default=180)
    return parser


def _selected_engines(parser, args, available) -> list[str]:
    if args.group:
        group = json.loads((project_cfg.CONFIG_DIR / "speech/asr/leaderboard_group.json").read_text(encoding="utf-8"))
        if not isinstance(group, dict):
            raise ValueError("Expected a JSON object")
        args.engines = [member["engine"] for member in group["members"]]
    engines = args.engines or list(available)
    for name in engines:
        if name not in available:
            parser.error(f"No resident adapter for {name}; see coverage ledger")
    return engines


def _engine_result(name, command, model, clips, args, run, deadline, context) -> dict[str, Any]:
    try:
        if time.monotonic() >= deadline:
            raise TimeoutError("Whole-run budget exhausted; engine not omitted")
        return _run_engine_result(
            name,
            command,
            model,
            clips,
            args.repeats,
            run,
            args.port,
            deadline,
            args.resources,
            execution_context=context,
        )
    except Exception as error:
        return {"engine": name, "status": "failed", "error": str(error), "summary": summarize_requests([])}


def main():
    parser = _parser()
    args = parser.parse_args()
    available = profiles(args.port)
    engines = _selected_engines(parser, args, available)
    if not args.run:
        print(json.dumps({key: value[0] for key, value in available.items()}, indent=2))
        return 0
    context = dict(require_native_execution("Resident ASR benchmark"))
    run = BenchmarkPaths(__file__).new_run()
    clips = prepare_corpus(run, args.corpus)[: args.clips]
    if args.language:
        for clip in clips:
            clip["language"] = args.language
    report: dict[str, Any] = {
        "name": "Resident ASR comparison",
        "execution_context": context,
        "clips": clips,
        "results": [],
        "group": args.group,
        "language_override": args.language,
        "measurement_scope": "Isolated ASR; saved Kokoro clips; no parallel LLM/TTS inference. Resources sampled after "
        "readiness; startup memory not measured.",
    }
    report["provenance"] = provenance.block(
        subject="Resident ASR comparison",
        config={
            "engines": engines,
            "group": args.group,
            "language_override": args.language,
            "measurement_scope": report["measurement_scope"],
        },
        frameworks=[provenance.framework_state(key) for key in sorted({_component(name) for name in engines})],
        models=[provenance.file_identity(name, available[name][1]) for name in engines],
    )

    report["coverage"] = coverage()
    deadline = time.monotonic() + args.budget
    for name in engines:
        command, model = available[name]
        result = _engine_result(name, command, model, clips, args, run, deadline, context)
        report["results"].append(result)
        (run.artifacts / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {"engine": name, "status": result["status"], "summary": result["summary"], "error": result.get("error")}
            ),
            flush=True,
        )
    report["status"] = "completed" if all(row["status"] == "completed" for row in report["results"]) else "failed"
    (run.artifacts / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[OUTPUT] {run.root}")
    return int(any(row["status"] != "completed" for row in report["results"]))


if __name__ == "__main__":
    consent.require(BENCHMARK_SECONDS)
    raise SystemExit(main())
