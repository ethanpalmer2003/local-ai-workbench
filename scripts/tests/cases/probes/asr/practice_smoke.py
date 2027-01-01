"""Opt-in saved-PCM practice gateway smoke. No microphone hardware or browser access.

The installed component that covers each startup engine's files. The launcher catalog stays the path owner
The page's default Silero setting: a whole-turn recognizer always waits this long for the turn to end.
"""

import argparse
import json
import subprocess
import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.shared import provenance
from scripts.benchmarks.shared.benchmark import BenchmarkLifecycle
from scripts.benchmarks.speech.asr.corpus import _default_corpus
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers import launch_util
from scripts.launchers.koboldcpp import kobold, kobold_lite
from scripts.launchers.llamacpp.language_practice import _start_tts, chat_command
from scripts.launchers.runtime.resources import monitor_process
from scripts.launchers.shared.media.audio import decode_audio, mono_resample
from scripts.launchers.shared.services import native
from scripts.launchers.shared.services.process import stop_owned
from scripts.launchers.speech.asr import selector, server, whispercpp
from scripts.launchers.speech.asr.shared import practice_models
from scripts.launchers.speech.both.audiocpp import asr, asr_qwen3
from scripts.shared.execution_context import require_native_execution
from scripts.shared.wait import http_ready
from scripts.tests.shared.native_suites import refuse_existing_sessions
from scripts.tests.shared.paths import CasePaths

ENGINE_COMPONENTS = {
    profile_cfg.AsrStartupEngine.AUDIOCPP: "audiocpp",
    profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: "audiocpp",
    profile_cfg.AsrStartupEngine.COHERE: "audiocpp",
    profile_cfg.AsrStartupEngine.NEMO: "speech/asr/nemo-speechcpp",
    profile_cfg.AsrStartupEngine.PARAKEET_STREAM: "speech/asr/parakeetcpp",
    profile_cfg.AsrStartupEngine.PARAKEET_V3: "speech/asr/parakeetcpp",
    profile_cfg.AsrStartupEngine.PARAKEET_FLUID: "speech/asr/parakeetcpp",
    profile_cfg.AsrStartupEngine.SPEECHCPP: "speech/asr/speechcpp",
    profile_cfg.AsrStartupEngine.WHISPER_VULKAN: "speech/asr/whispercpp",
    profile_cfg.AsrStartupEngine.QWEN3_ASR: "llamacpp",
    profile_cfg.AsrStartupEngine.GEMMA_AUDIO: "llamacpp",
}


def post(base: str, path: str, body: dict[str, Any] | bytes, binary: bool = False) -> Any:
    data = body if binary else json.dumps(body).encode()
    response = requests.post(
        base + path,
        data=data,
        headers={"Content-Type": "application/octet-stream" if binary else "application/json"},
        timeout=45,
    )
    response.raise_for_status()
    return response.content if path == "/v1/audio/speech" else response.json()


def engine_model(engine: profile_cfg.AsrStartupEngine) -> Path:
    """The weights a startup engine loads."""
    return selector.model(engine)


@dataclass(frozen=True)
class SmokeConfig:
    engine: profile_cfg.AsrStartupEngine
    vad_port: int = 19193
    audio_internal_port: int = 19193
    chat_port: int = 19194
    proxy_port: int = 19195
    engine_port: int = 19196
    kobold_model: str = "llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf"

    @property
    def audio_service(self) -> speech_cfg.AudiocppStartupRequestServiceSettings:
        return replace(speech_cfg.AUDIOCPP_SERVICE, internal_port=self.audio_internal_port)

    @property
    def kobold_service(self) -> speech_cfg.KoboldcppStartupServiceSettings:
        return replace(
            speech_cfg.KOBOLDCPP_SERVICE,
            transcription_engine=self.engine,
            speech_engine=profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP,
            model=self.kobold_model,
            streaming_ui_port=self.proxy_port,
        )

    @property
    def kobold_args(self) -> dict[str, Any]:
        return {**speech_cfg.KOBOLDCPP_KCPPS_ARGS, "port": self.chat_port, "port_param": self.chat_port}

    @property
    def whisper(self) -> speech_cfg.WhispercppAsrStartupRequestSettings:
        return replace(speech_cfg.WHISPERCPP_ASR, port=self.engine_port)

    @property
    def resident(self) -> dict[profile_cfg.AsrStartupEngine, speech_cfg.ResidentAsrStartupSettings]:
        return {
            profile_cfg.AsrStartupEngine.NEMO: replace(speech_cfg.NEMO_SPEECHCPP_ASR, port=self.engine_port),
            profile_cfg.AsrStartupEngine.SPEECHCPP: replace(speech_cfg.SPEECHCPP_ASR, port=self.engine_port),
            profile_cfg.AsrStartupEngine.PARAKEET_STREAM: replace(
                speech_cfg.PARAKEETCPP_STREAM_ASR, port=self.engine_port
            ),
            profile_cfg.AsrStartupEngine.PARAKEET_V3: replace(speech_cfg.PARAKEETCPP_V3_ASR, port=self.engine_port),
            profile_cfg.AsrStartupEngine.PARAKEET_FLUID: replace(
                speech_cfg.PARAKEETCPP_FLUID_ASR, port=self.engine_port
            ),
        }

    @property
    def asr_base(self) -> str:
        return f"http://127.0.0.1:{self.vad_port}"

    @property
    def speech_base(self) -> str:
        if self.engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
            return self.asr_base
        return f"http://127.0.0.1:{self.audio_internal_port}"


def _gateway_thread(runtime, engine, config: SmokeConfig, on_server, errors) -> threading.Thread:
    def run_gateway():
        try:
            if runtime == "llamacpp":
                server.run_proxy(
                    engine,
                    "127.0.0.1",
                    config.proxy_port,
                    f"http://127.0.0.1:{config.chat_port}",
                    config.speech_base,
                    on_server,
                )
            else:
                kobold_lite.run_proxy(
                    service=config.kobold_service,
                    audio_service=config.audio_service,
                    speech_base=config.speech_base,
                    upstream_port=config.chat_port,
                    on_server=on_server,
                )
        except Exception as error:
            errors.append(str(error))

    thread = threading.Thread(target=run_gateway, daemon=True)
    thread.start()
    return thread


def _start_chat(runtime, config: SmokeConfig):
    """Required existing-session discovery. Never stop it."""
    if runtime == "llamacpp":
        launch_util.llama_server_running()
        command = chat_command()
        files = (speech_cfg.GEMMA_AUDIO_ASR.exe, speech_cfg.GEMMA_AUDIO_ASR.model)
    else:
        service = config.kobold_service
        command = kobold.server_command("shared", service=service, kcpps_args=config.kobold_args)
        files = (service.exe, speech_cfg.GEMMA_AUDIO_ASR.model)
    command[command.index("--port") + 1] = str(config.chat_port)
    return native.start_server(
        command,
        files,
        config.chat_port,
        f"Practice {runtime} smoke",
        lambda: http_ready(
            f"http://127.0.0.1:{config.chat_port}" + ("/health" if runtime == "llamacpp" else "/api/extra/version")
        ),
        lambda: native.matches(command),
        component_key=runtime,
    )


def _await_gateway(base, errors):
    from scripts.shared.wait import wait_ready

    wait_ready(
        lambda: http_ready(base + "/health"),
        10,
        label="practice gateway",
        process=None,
        interval=0.05,
        fail=lambda: str(errors) if errors else None,
    )


def _stream_pcm(base, token, pcm):
    events = []
    started = time.perf_counter()
    for offset in range(0, len(pcm), 4096):
        block = pcm[offset : offset + 4096]
        time.sleep(max(0, (offset + len(block)) / 32000 - (time.perf_counter() - started)))
        events.extend(post(base, f"/asr/live/{token}/audio", block, True)["events"])
    for _ in range(100):
        if any(event.get("type") == "transcript.text.done" for event in events):
            break
        events.extend(post(base, f"/asr/live/{token}/audio", b"", True)["events"])
        time.sleep(0.03)
    return events


def _chat_reply(base, prompt):
    reply = post(
        base,
        "/v1/chat/completions",
        {
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 192,
            "stream": False,
            "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    text = reply["choices"][0]["message"]["content"]
    if not text or not text.strip():
        raise RuntimeError(f"Gemma returned no spoken content: {reply}")
    return text


def _speech(base, text):
    audio = post(
        base, "/v1/audio/speech", {"input": text, "voice": "af_heart", "response_format": "wav", "stream": False}
    )
    if audio[:4] != b"RIFF":
        raise RuntimeError("Empty chat reply or invalid speech WAV")
    return audio


def _final_transcript(events):
    finals = [event for event in events if event.get("type") == "transcript.text.done"]
    if len(finals) != 1 or not finals[0].get("text"):
        raise RuntimeError(f"Expected one complete automatic transcript: {events}")
    return finals[0]


@dataclass(frozen=True)
class SavedPcmPass:
    """What one saved-PCM pass produced, so the report reads by name rather than by position."""

    timing: Any
    started: float
    events: list[dict[str, Any]]
    final: dict[str, Any]
    text: str
    audio: bytes


def _saved_pcm_pass(base: str, token: str | None, pcm: bytes, timer: BenchmarkLifecycle) -> SavedPcmPass:
    """One saved-PCM pass: stream, transcribe, answer and speak. Returns what the report records."""
    with timer.request() as timing:
        started = time.perf_counter()
        events = _stream_pcm(base, token, pcm)
        final = _final_transcript(events)
        text = _chat_reply(base, final["text"] + " Reply in one short English sentence.")
        audio = _speech(base, text)
    return SavedPcmPass(timing, started, events, final, text, audio)


class SmokeSession:
    """One runtime's chat server with the practice gateway in front of it, on the smoke's fixed ports."""

    chat_port = 19194
    proxy_port = 19195

    def __init__(
        self, runtime: str, engine: profile_cfg.AsrStartupEngine, errors: list[str], config: SmokeConfig | None = None
    ) -> None:
        self.runtime, self.engine, self.errors = runtime, engine, errors
        self.config = SmokeConfig(engine) if config is None else config
        self.chat_port = self.config.chat_port
        self.proxy_port = self.config.proxy_port
        self.base = f"http://127.0.0.1:{self.proxy_port}"
        self.process: subprocess.Popen[Any] | None = None
        self.gateway: Any = None
        self.thread: threading.Thread | None = None

    def _on_server(self, value: Any) -> None:
        self.gateway = value

    def cleanup(self) -> None:
        if self.gateway:
            self.gateway.shutdown()
        if self.thread:
            self.thread.join(timeout=10)
        if self.process:
            stop_owned(self.process)

    def setup(self) -> None:
        if launch_util.port_listening(self.proxy_port):
            raise RuntimeError("Smoke gateway port occupied; no session stopped")
        self.process = _start_chat(self.runtime, self.config)
        self.thread = _gateway_thread(self.runtime, self.engine, self.config, self._on_server, self.errors)
        _await_gateway(self.base, self.errors)

    def timer(self) -> BenchmarkLifecycle:
        return BenchmarkLifecycle(
            lambda: str(self.process.pid) if self.process else "reused-matching-server", self.cleanup
        )


def _live_latency(item: SavedPcmPass) -> dict[str, float | None]:
    """Where one microphone-style pass spent its time, measured from the audio it streamed."""
    return {
        "first_partial_seconds": next(
            (
                event["observed_at"] - item.started
                for event in item.events
                if event.get("type") in ("transcript.text.delta", "transcript.text.snapshot")
                and (event.get("delta") or event.get("text"))
            ),
            None,
        ),
        "final_after_vad_end_seconds": item.final["observed_at"]
        - item.started
        - (item.final["speech_end_sample"] - 512) / 16000,
    }


def _record_live_pass(passes: list[SavedPcmPass], report: dict[str, Any]) -> None:
    """The row the report keeps for microphone-style passes: the last pass plus every pass' latencies."""
    last = passes[-1]
    report.update(
        status="completed",
        transcript=last.final["text"],
        reply=last.text,
        wav_bytes=len(last.audio),
        timing=last.timing.record(),
        passes=[_live_latency(item) for item in passes],
        final_event=last.final,
        **_live_latency(last),
    )


def _live_arm(session: SmokeSession, pcm: bytes, report: dict[str, Any], repeats: int) -> None:
    """A microphone-style pass: stream the saved PCM through the gateway's automatic Silero turns.

    a fresh session per pass keeps speech_end_sample inside one turn instead of
      accumulating across passes, which made the final-after-speech-end value negative
    """
    token = None

    def start_vad():
        nonlocal token
        token = post(session.base, "/asr/live/start", {"language": "en"})["session"]

    def stop_vad() -> None:
        if token:
            post(session.base, f"/asr/live/{token}/stop", b"", True)

    timer = session.timer()
    vad_timer = BenchmarkLifecycle(lambda: token or "", stop_vad)
    try:
        with timer, vad_timer:
            timer.prepare(session.setup, combined=True)
            timer.warmup(lambda: http_ready(session.base + "/health"))
            vad_timer.prepare(start_vad, combined=True)
            vad_timer.warmup(lambda: post(session.base, f"/asr/live/{token}/audio", bytes(1024), True))
            passes = []
            for index in range(repeats):
                passes.append(_saved_pcm_pass(session.base, token, pcm, timer))
                if index + 1 < repeats:
                    stop_vad()
                    start_vad()
            _record_live_pass(passes, report)
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["benchmark"] = timer.record()
        report["vad_benchmark"] = vad_timer.record()


def exercise(
    runtime: str,
    pcm: bytes,
    report: dict[str, Any],
    engine: profile_cfg.AsrStartupEngine = profile_cfg.AsrStartupEngine.AUDIOCPP,
    repeats: int = 1,
    config: SmokeConfig | None = None,
):
    session = SmokeSession(runtime, engine, [], config)
    _live_arm(session, pcm, report, repeats)


def _start_speech_engine(engine: profile_cfg.AsrStartupEngine, config: SmokeConfig):
    if engine in profile_cfg.AUDIOCPP_ASR_ENGINES:
        starter = asr_qwen3.start if engine == profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP else asr.start
        return starter(port=config.vad_port)
    return _start_tts(config.audio_service)


def _start_asr_engine(engine: profile_cfg.AsrStartupEngine, config: SmokeConfig):
    if engine == profile_cfg.AsrStartupEngine.WHISPER_VULKAN:
        return whispercpp.start(settings=config.whisper)
    return selector.backend(engine, resident=config.resident).start()


def _recognize_upload(
    engine: profile_cfg.AsrStartupEngine, upload: tuple[bytes, str], config: SmokeConfig
) -> tuple[bytes, str]:
    if engine == profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP:
        return asr_qwen3.transcribe(*upload, base_url=config.asr_base)
    if engine == profile_cfg.AsrStartupEngine.AUDIOCPP:
        return asr.transcribe(*upload, base_url=config.asr_base)
    if engine == profile_cfg.AsrStartupEngine.WHISPER_VULKAN:
        return whispercpp.transcribe(*upload, settings=config.whisper)
    return selector.backend(engine, resident=config.resident).transcribe(*upload)


def main():
    """The gateway normalizes voice fields per TTS family. The smoke uses the same call."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtimes", nargs="+", choices=("llamacpp", "koboldcpp"), default=("llamacpp", "koboldcpp"))
    parser.add_argument(
        "--engine",
        choices=(
            "audiocpp-nemotron",
            "audiocpp-qwen3",
            "nemo-speechcpp",
            "parakeetcpp-nemotron-streaming",
            "speechcpp",
            "whispercpp-vulkan-fa",
            "parakeetcpp-v3",
            "parakeetcpp-fluid",
        ),
        default="audiocpp-nemotron",
    )
    parser.add_argument("--resources", action="store_true", help="Sample ASR process CPU/RSS and GPU memory")
    parser.add_argument("--repeats", type=int, choices=range(1, 4), default=1, help="saved-PCM passes per runtime")
    args = parser.parse_args()
    engine = profile_cfg.AsrStartupEngine(args.engine)
    config = SmokeConfig(engine)
    context = require_native_execution("Practice gateway smoke")
    refuse_existing_sessions([19193, 19194, 19195, 19196])
    run = CasePaths(__file__).new_run()
    report: dict[str, Any] = {
        "execution_context": context,
        "scope": "Saved PCM through both gateways; no browser microphone/echo/quality evaluation",
        "runtimes": {},
        "engine": args.engine,
    }
    report["provenance"] = provenance.block(
        subject="Practice gateway smoke",
        config={"engine": report["engine"], "runtimes": list(args.runtimes), "scope": report["scope"]},
        frameworks=[
            provenance.framework_state(key) for key in sorted({"audiocpp", ENGINE_COMPONENTS[engine], *args.runtimes})
        ],
        models=[
            provenance.file_identity("chat", speech_cfg.GEMMA_AUDIO_ASR.model),
            provenance.file_identity("asr", engine_model(engine)),
            provenance.file_identity("tts", Path(practice_models.tts_spec()["path"])),
        ],
    )
    samples, rate = decode_audio(Path(_default_corpus()[0]["file"]))
    clip_samples = mono_resample(samples, rate, clip=True)
    pcm = (clip_samples * 32767).astype("<i2").tobytes()
    pcm += bytes(64000)
    pcm = pcm.ljust((len(pcm) + 1023) // 1024 * 1024, b"\0")
    process = None
    started = time.perf_counter()

    def start_speech():
        nonlocal process
        process = _start_speech_engine(engine, config)

    speech_timer = BenchmarkLifecycle(
        lambda: str(process.pid) if process else "reused-matching-server",
        lambda: stop_owned(process) if process else None,
    )
    asr_process = None

    def start_asr():
        nonlocal asr_process
        asr_process = _start_asr_engine(engine, config)

    asr_timer = BenchmarkLifecycle(
        lambda: str(asr_process.pid) if asr_process else "shared-or-reused",
        lambda: stop_owned(asr_process) if asr_process else None,
    )
    try:
        with speech_timer, asr_timer:
            speech_timer.prepare(start_speech, combined=True)
            speech_timer.warmup(
                lambda: post(
                    config.speech_base,
                    "/v1/audio/speech",
                    practice_models.speech_body(
                        {"model": profile_cfg.LANGUAGE_PRACTICE.tts_model, "input": "Hello.", "response_format": "wav"}
                    ),
                )
            )
            if selector.external(engine) and engine not in profile_cfg.AUDIOCPP_ASR_ENGINES:
                asr_timer.prepare(start_asr, combined=True)
            from scripts.launchers.shared.transport.multipart import audio_upload

            upload = audio_upload(
                Path(_default_corpus()[0]["file"]).read_bytes(), {"language": "en", "response_format": "json"}
            )
            recognizer_timer = speech_timer if engine in profile_cfg.AUDIOCPP_ASR_ENGINES else asr_timer
            recognizer_timer.warmup(lambda: _recognize_upload(engine, upload, config))
            target = asr_process or process
            module = (
                "scripts.launchers.speech.asr.parakeetcpp.streaming_server"
                if engine == profile_cfg.AsrStartupEngine.PARAKEET_STREAM
                else None
            )
            monitor = (
                monitor_process(target, run.logs / "asr-vram.jsonl", worker_module=module)
                if args.resources and target
                else nullcontext({})
            )
            with monitor as resources:
                for runtime in args.runtimes:
                    row = report["runtimes"][runtime] = {}
                    exercise(runtime, pcm, row, engine, args.repeats, config)
            report["asr_resources"] = resources
    finally:
        report.update(
            name="Practice gateway smoke",
            category="asr",
            total_seconds=time.perf_counter() - started,
            status="completed"
            if len(report["runtimes"]) == len(args.runtimes)
            and all(row.get("status") == "completed" for row in report["runtimes"].values())
            else "failed",
            speech_benchmark=speech_timer.record(),
            asr_benchmark=asr_timer.record(),
        )
        run.write_report(report)
        print(run.artifacts / "report.json")


if __name__ == "__main__":
    main()
