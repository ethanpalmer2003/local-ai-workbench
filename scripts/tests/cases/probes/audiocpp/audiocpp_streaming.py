"""Compare Breeze streaming controls with fixed standalone text."""

import argparse
import base64
import http.client
import json
import statistics
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, cast

import requests

from scripts.benchmarks.shared import provenance
from scripts.benchmarks.shared.backends import _backend_sessions
from scripts.benchmarks.shared.benchmark import BenchmarkLifecycle
from scripts.benchmarks.shared.resources import BenchmarkResources
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.runtime.service_identity import _audio_identity
from scripts.shared.alternation import measured_order
from scripts.tests.shared.paths import CasePaths, RunPaths


def buffer_metrics(chunks: list[dict[str, float]], buffer: float) -> dict[str, float | int]:
    end = 0.0
    gaps = 0
    gap_seconds = 0.0
    for index, chunk in enumerate(chunks):
        arrival = chunk["arrival"]
        if index == 0:
            end = arrival + buffer + 0.02
        elif end < arrival + 0.01:
            gaps += 1
            gap_seconds += max(0.0, arrival - end)
            end = arrival + buffer + 0.02
        end += chunk["duration"]
    return {"underruns": gaps, "late_seconds": gap_seconds}


def write_summary(artifacts: Path, report: dict[str, Any]) -> None:
    (artifacts / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = [
        "# Breeze streaming comparison",
        "",
        report["conditions"],
        "",
        "| Profile | Samples | Median first data (s) | Largest simulated startup buffer (s) | Median generation/audio "
        "ratio |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for item in report["summary"]:
        lines.append(
            f"| {item['profile']} | {item['samples']} | {item['median_first_data_s']:.3f} | {item['max_required_buffer_s']:.3f} | {item['median_rtf']:.3f} |"
        )
    lines.extend(
        [
            "",
            "Unsupported profiles: " + ", ".join(report["unsupported_profiles"]),
            "",
            "First-data latency excludes the player buffer. Ratios above 1 mean generation took longer than the audio "
            "duration. Buffer estimates reproduce recorded chunk arrival timing; they do not guarantee future playback "
            "or score speech quality.",
        ]
    )
    for limitation in report.get("limitations", []):
        lines.extend(["", limitation])
    (artifacts / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def measure(text: str, options: dict[str, object], wav_path: Path, timeout: float = 60) -> dict[str, Any]:
    payload = {"input": text, "stream": True, "response_format": "pcm", "stream_format": "sse", "options": options}
    url = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}/v1/audio/speech"
    started = time.perf_counter()
    chunks = []
    pcm = bytearray()
    complete = False
    stream_finished: float | None = None
    with requests.post(url, json=cast(Any, payload), timeout=timeout, stream=True) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                complete = True
                stream_finished = time.perf_counter()
                break
            event = json.loads(data)
            if event.get("error") or event.get("type") == "error":
                return {"error": event, "elapsed": time.perf_counter() - started}
            if event.get("type") == "speech.audio.delta":
                chunk = base64.b64decode(event["audio"])
                chunks.append({"arrival": time.perf_counter() - started, "duration": len(chunk) / 48000})
                pcm.extend(chunk)
    if not complete or not chunks:
        raise RuntimeError("Incomplete or empty audio stream")
    assert stream_finished is not None
    with wave.open(str(wav_path), "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    duration = len(pcm) / 48000
    consumed = 0.0
    required = 0.0
    for chunk in chunks:
        required = max(required, chunk["arrival"] - chunks[0]["arrival"] - consumed)
        consumed += chunk["duration"]
    elapsed = stream_finished - started
    return {
        "elapsed": elapsed,
        "first_data": chunks[0]["arrival"],
        "audio_seconds": duration,
        "rtf": elapsed / duration,
        "minimum_buffer_seconds": required + 0.03,
        "chunks": chunks,
        "buffers": {
            str(buffer): buffer_metrics(chunks, buffer)
            for buffer in (0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument(
        "--start-backends",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="start missing task-owned backends and stop them afterward",
    )
    parser.add_argument("--budget-seconds", type=float, default=240)
    parser.add_argument("--request-timeout", type=float, default=60)
    parser.add_argument("--profiles", nargs="+", help="run only named profiles")
    parser.add_argument("--texts", nargs="+", choices=("short", "long"), help="select text cases")
    args = parser.parse_args()
    run = CasePaths(__file__).new_run()
    setup_started = time.perf_counter()
    with _backend_sessions(run, ("audio",), args.start_backends) as memory:
        run_comparison(args, run, memory, time.perf_counter() - setup_started)


STREAM_PROFILES: dict[str, dict[str, object]] = {
    "installed-default": {},
    "frames-8": {"stream_frames_per_event": 8},
    "frames-16": {"stream_frames_per_event": 16},
    "frames-16-lookahead-0": {"stream_frames_per_event": 16, "stream_lookahead_margin": 0},
    "lookahead-0": {"stream_lookahead_margin": 0},
    "lookahead-12": {"stream_lookahead_margin": 12},
    "upstream-low-latency": {
        "stream_chunk_policy": "grow",
        "stream_frames_per_event": 16,
        "stream_lookahead_margin": 0,
    },
    "upstream-conservative": {
        "stream_chunk_policy": "fixed",
        "stream_frames_per_event": 16,
        "stream_lookahead_margin": 12,
    },
}

STREAM_TEXTS: dict[str, str] = {
    "short": "Hello there. This is a streaming speech test. How are you doing today?",
    "long": "Hello there, I am glad you made it back. We should take a moment to think this through before we move. "
    "There is no need to rush into anything. Tell me what you noticed outside, and then we can decide together "
    "what to do next.",
}


def _selected(options: dict[str, Any], requested: list[str] | None) -> dict[str, Any]:
    return {name: options[name] for name in requested} if requested else dict(options)


def _fetch_server_models(run: RunPaths) -> None:
    url = f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.port}/v1/models?include_params=true&include_session_options=true"
    models = requests.get(url, timeout=10)
    models.raise_for_status()
    (run.artifacts / "server-models.json").write_bytes(models.content)


def _tts_models(run: RunPaths) -> list[provenance.ModelIdentity]:
    """The speech weights the running server had configured, so the row can be judged later."""
    try:
        payload = json.loads((run.artifacts / "server-models.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [
        provenance.file_identity(str(item.get("id", "tts")), Path(str(item["path"])))
        for item in payload.get("data") or []
        if isinstance(item, dict) and item.get("task") == "tts" and item.get("path")
    ]


def _start_lifecycle(
    args: argparse.Namespace, run: RunPaths, memory: BenchmarkResources, setup_seconds: float
) -> BenchmarkLifecycle:
    memory.stage = "warmup"
    lifecycle = BenchmarkLifecycle(_audio_identity)
    lifecycle.adopt_prepared(setup_seconds, acquisition=True)
    warmups: list[dict[str, Any]] = []
    lifecycle.warmup(
        lambda: warmups.append(
            measure("A short warmup.", {"seed": "0"}, run.artifacts / "warmup.wav", args.request_timeout)
        ),
        includes_model_load=True,
    )
    if "error" in warmups[0]:
        raise RuntimeError(warmups[0]["error"])
    return lifecycle


@dataclass(frozen=True)
class _ProfileCase:
    name: str
    text_case: str
    text: str
    options: dict[str, object]
    repeat: int


@dataclass(frozen=True)
class _SweepContext:
    args: argparse.Namespace
    run: RunPaths
    lifecycle: BenchmarkLifecycle
    memory: BenchmarkResources
    profiles: dict[str, dict[str, object]]
    deadline: float
    unsupported: set[str]
    results: list[dict[str, Any]]


def _measure_profile(context: _SweepContext, case: _ProfileCase) -> dict[str, Any]:
    wav_path = context.run.artifacts / f"{case.name}-{case.text_case}-{case.repeat}.wav"
    result: dict[str, Any]
    try:
        result, timing = context.lifecycle.measure(
            lambda: measure(case.text, case.options, wav_path, context.args.request_timeout),
            accept=lambda value: not value.get("error"),
        )
        result.update(timing)
    except (OSError, requests.RequestException, http.client.HTTPException) as error:
        result = {"error": str(error), "transport_failure": True}
    result.update(profile=case.name, text_case=case.text_case, repeat=case.repeat, options=case.options)
    return result


def _run_text(context: _SweepContext, text_case: str, text: str, names: list[str], repeat: int) -> tuple[bool, bool]:
    """Measure one text with every remaining profile. Returns (timed_out, transport_failed)."""
    for name in names:
        if name in context.unsupported:
            continue
        if time.perf_counter() > context.deadline - (context.args.request_timeout + 5):
            return True, False
        options: dict[str, object] = {"seed": str(1234 + repeat), **context.profiles[name]}
        context.memory.stage = f"{name}-{text_case}-{repeat}"
        result = _measure_profile(context, _ProfileCase(name, text_case, text, options, repeat))
        context.results.append(result)
        if result.get("error"):
            context.unsupported.add(name)
        (context.run.artifacts / "timings.json").write_text(json.dumps(context.results, indent=2), encoding="utf-8")
        print(json.dumps({key: value for key, value in result.items() if key not in ("chunks", "buffers")}), flush=True)
        if result.get("transport_failure"):
            return False, True
    return False, False


class SweepResult(NamedTuple):
    """What one sweep produced: rows, unsupported profiles, and whether it stopped early."""

    results: list[dict[str, Any]]
    unsupported: set[str]
    timed_out: bool
    transport_failed: bool


def _sweep(
    profiles: dict[str, dict[str, object]],
    texts: dict[str, str],
    args: argparse.Namespace,
    run: RunPaths,
    lifecycle: BenchmarkLifecycle,
    memory: BenchmarkResources,
    deadline: float,
) -> SweepResult:
    """Alternate profile order to reduce warm-cache and temperature bias."""
    results: list[dict[str, Any]] = []
    unsupported: set[str] = set()
    context = _SweepContext(args, run, lifecycle, memory, profiles, deadline, unsupported, results)
    for repeat in range(args.repeats):
        names = list(measured_order(profiles, repeat))
        for text_case, text in texts.items():
            timed_out, transport_failed = _run_text(context, text_case, text, names, repeat)
            if timed_out or transport_failed:
                return SweepResult(results, unsupported, timed_out, transport_failed)
    return SweepResult(results, unsupported, False, False)


def _summary(profiles: dict[str, dict[str, object]], results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary = []
    for name in profiles:
        good = [result for result in results if result["profile"] == name and not result.get("error")]
        if not good:
            continue
        summary.append(
            {
                "profile": name,
                "samples": len(good),
                "median_first_data_s": statistics.median(result["first_data"] for result in good),
                "max_required_buffer_s": max(result["minimum_buffer_seconds"] for result in good),
                "median_rtf": statistics.median(result["rtf"] for result in good),
            }
        )
    return summary


def run_comparison(args: argparse.Namespace, run: RunPaths, memory: BenchmarkResources, setup_seconds: float) -> None:
    started = time.perf_counter()
    deadline = started + args.budget_seconds
    _fetch_server_models(run)
    lifecycle = _start_lifecycle(args, run, memory, setup_seconds)
    profiles = _selected(STREAM_PROFILES, args.profiles)
    texts = _selected(STREAM_TEXTS, args.texts)
    results, unsupported, timed_out, transport_failed = _sweep(profiles, texts, args, run, lifecycle, memory, deadline)
    report: dict[str, Any] = {
        "benchmark": lifecycle.record(),
        "setup_boundary": "Backend session acquisition including monitor setup; original load time unavailable for reused "
        "services",
        "summary": _summary(profiles, results),
        "unsupported_profiles": sorted(unsupported),
        "time_budget_reached": timed_out,
        "transport_failure": transport_failed,
        "elapsed": time.perf_counter() - started,
        "conditions": "Standalone TTS only; no LLM requests initiated. PCM assumed mono s16le 24 kHz. First-data excludes "
        "playback buffering. Buffer results are simulated from real arrivals. All profiles use the same "
        "text/seed for each matched comparison.",
    }
    identity = provenance.block(
        subject="speech/both/audiocpp/audiocpp_streaming",
        config={"profiles": list(profiles), "texts": list(texts), "budget_seconds": args.budget_seconds},
        frameworks=[provenance.framework_state("speech/both/audiocpp")],
        models=_tts_models(run),
    )
    report["provenance"] = identity
    write_summary(run.artifacts, report)
    run.write_report(
        {
            "name": "speech/both/audiocpp/audiocpp_streaming",
            "category": "audiocpp",
            "status": "failed" if transport_failed else "completed",
            "total_seconds": report["elapsed"],
            "provenance": identity,
        }
    )
    print(json.dumps(report, indent=2))
    print(run.artifacts)


if __name__ == "__main__":
    main()
