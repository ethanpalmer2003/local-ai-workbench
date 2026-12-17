"""Compare Kobold Lite text delivery modes using one completed chat model reply."""

import argparse
import json
import time
import wave
from pathlib import Path
from typing import Any

from scripts.benchmarks.koboldcpp.kobold_helpers import kobold_reply, speech_request, split_text
from scripts.benchmarks.shared import provenance
from scripts.benchmarks.shared.backends import _backend_sessions
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.audiocpp import server as audio_cfg
from scripts.shared.execution_context import require_native_execution
from scripts.tests.shared.paths import CasePaths

MODES = ("narration", "sentences", "whole")


def simulated_underruns(chunks: list[dict[str, float]], buffer_seconds: float) -> int:
    playback_end = 0.0
    underruns = 0
    for index, chunk in enumerate(chunks):
        arrival = chunk["arrival"]
        if index == 0:
            playback_end = arrival + buffer_seconds + 0.02
        elif playback_end < arrival + 0.01:
            underruns += 1
            playback_end = arrival + buffer_seconds + 0.02
        playback_end += chunk["duration"]
    return underruns


def run(timeout: float, max_tokens: int, context: dict[str, Any]) -> Path:
    """The completed chat model response is reused. These requests never overlap LLM generation."""
    started = time.perf_counter()
    case = CasePaths(__file__)
    paths = case.new_run()
    with _backend_sessions(paths, ("kobold", "audio")) as memory:
        memory.stage = "chat-generation"
        generated = kobold_reply(timeout, max_tokens)
        (paths.artifacts / "chat-reply.txt").write_text(generated["text"] + "\n", encoding="utf-8")
        warmup_text = split_text(generated["text"], "narration")[0]
        memory.stage = "breeze-warmup"
        warmup = speech_request(warmup_text, timeout)

        per_mode: dict[str, dict[str, Any]] = {}
        for mode in MODES:
            memory.stage = f"breeze-{mode}"
            chunks = split_text(generated["text"], mode)
            pcm = bytearray()
            requests = []
            underruns = 0
            generation_start = time.perf_counter()
            for index, chunk in enumerate(chunks):
                measured = speech_request(chunk, timeout)
                pcm.extend(measured.pop("pcm"))
                underruns += simulated_underruns(measured["chunks"], 2.0)
                requests.append({"index": index, "text": chunk, **measured})
            mode_elapsed = time.perf_counter() - generation_start
            audio_seconds = len(pcm) / 48000
            wav_path = paths.artifacts / f"{mode}.wav"
            with wave.open(str(wav_path), "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                wav.writeframes(pcm)
            per_mode[mode] = {
                "chunk_count": len(chunks),
                "chunks": chunks,
                "requests": requests,
                "total_tts_seconds": mode_elapsed,
                "audio_seconds": audio_seconds,
                "rtf": mode_elapsed / audio_seconds if audio_seconds else None,
                "simulated_underruns_at_2s": underruns,
                "wav": wav_path.name,
            }
            print(
                json.dumps(
                    {"mode": mode, **{k: v for k, v in per_mode[mode].items() if k not in ("chunks", "requests")}}
                ),
                flush=True,
            )

    audio_model = next(
        Path(model["path"])
        for model in audio_cfg.read(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]))["models"]
        if model["id"] == speech_cfg.AUDIOCPP_SERVICE.model
    )
    report = {
        "name": "Kobold chat model reply delivered to Breeze through AudioCpp proxy",
        "execution_context": context,
        "model": speech_cfg.KOBOLDCPP_SERVICE.model,
        "audiocpp_model": speech_cfg.AUDIOCPP_SERVICE.model,
        "voice": speech_cfg.AUDIOCPP_SERVICE.voice,
        "playback_buffer_ms": 2000,
        "provenance": provenance.block(
            subject="Kobold to Breeze delivery modes",
            config={"execution_context": context, "playback_buffer_ms": 2000},
            frameworks=[provenance.framework_state("koboldcpp"), provenance.framework_state("audiocpp")],
            models=[
                provenance.file_identity("chat", speech_cfg.kobold_chat_model_path()),
                provenance.file_identity("speech", audio_model),
            ],
        ),
        "generation": {key: value for key, value in generated.items() if key != "text"},
        "warmup": {key: value for key, value in warmup.items() if key != "pcm" and key != "chunks"},
        "llm_generation_finished_before_tts": True,
        "delivery_modes": per_mode,
        "limits": [
            "One completed chat model reply is reused across the three modes; TTS does not run during LLM generation.",
            "Underruns are simulated per request at 2 seconds; browser playback and queue transition gaps are unmeasured.",
        ],
    }
    (paths.artifacts / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Sequential chat model to Breeze delivery modes",
        "",
        f"- chat model generation: {generated['elapsed_seconds']:.2f}s.",
        "- Same completed reply in each mode; generated-text warmup excluded.",
        "- chat model remained loaded; generation finished before TTS.",
        "",
        "| Kobold Lite mode | Requests | Audio (s) | TTS time (s) | RTF | Simulated underruns at 2 s |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, result in per_mode.items():
        lines.append(
            f"| {mode} | {result['chunk_count']} | {result['audio_seconds']:.2f} | "
            f"{result['total_tts_seconds']:.2f} | {result['rtf']:.2f} | {result['simulated_underruns_at_2s']} |"
        )
    lines.extend(["", "- Underruns: per-request simulation; browser playback and queue transition gaps unmeasured."])
    (paths.artifacts / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    paths.write_report(
        {
            "name": "Kobold to Breeze delivery modes",
            "category": "probes",
            "status": "completed",
            "total_seconds": time.perf_counter() - started,
            "reasoning": "Same generated reply tested through three proxy delivery modes; browser playback remains unverified.",
            "execution_context": context,
            "provenance": report["provenance"],
        }
    )
    return paths.artifacts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-tokens", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=45)
    args = parser.parse_args()
    if speech_cfg.AUDIOCPP_SERVICE.model != speech_cfg.AudiocppModel.BREEZE_TTS.value:
        raise RuntimeError("Select Breeze 2 as the AudioCpp proxy model before running this probe")
    context = dict(require_native_execution("Kobold/Breeze comparison"))
    print(json.dumps({"execution_context": context}), flush=True)
    artifacts = run(args.timeout, args.max_tokens, context)
    print(artifacts)


if __name__ == "__main__":
    main()
