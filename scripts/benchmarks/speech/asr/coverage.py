"""Explicit ASR coverage, including adapters that cannot yet enter resident rankings."""

import argparse
import json

from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES

PROFILES = {
    "nemo-speechcpp": (
        "resident-compare",
        "resident-validated",
        "Nemotron; offline HTTP validated, live latency pending",
        "Stateful streaming. Multilingual",
        "Shared Silero practice controller connected. Runtime endpointing set to 10 s so Silero covers the "
        "700 ms turn end",
    ),
    "speechcpp": (
        "resident-compare",
        "resident-validated",
        "Qwen 0.6B; offline HTTP validated, VAD/Realtime pending",
        "VAD-delimited live utterances. Multilingual",
        "Silero in native live mode. Shared automatic practice turns use completed-segment decoding",
    ),
    "audiocpp-vulkan": (
        "resident-compare",
        "resident-validated",
        "Nemotron; persistent ASR HTTP",
        "Stateful streaming. Multilingual",
        "Silero turn controller connected and tested with Vulkan",
    ),
    "whispercpp-vulkan-fa": (
        "resident-compare",
        "resident-validated",
        "Large-v3-turbo Q5; flash attention",
        "Offline. Upstream windowed live example",
        "Shared Silero automatic practice turns. Native server VAD remains off",
    ),
    "llamacpp-qwen-1.7b": (
        "resident-compare",
        "resident-validated",
        "Qwen main model plus audio projector",
        "Completed audio requests in this adapter",
        "External gating needed. Toolkit streaming does not establish this port's support",
    ),
    "llamacpp-cohere2": (
        "resident-compare",
        "resident-validated",
        "Cohere Transcribe 2.0 Q8_0 model plus Q8_0 audio projector",
        "Offline completed-turn. Multilingual",
        "External gating needed. Separate llama.cpp audio server",
    ),
    "llamacpp-gemma-audio": (
        "resident-compare",
        "resident-validated",
        "Gemma E4B audio prompting",
        "Prompted completed clips, maximum 30 seconds",
        "External gating needed. No incremental adapter",
    ),
    "audiocpp-cohere2": (
        "resident-compare",
        "resident-validated",
        "Cohere Transcribe 2.0 Q8; FLEURS screen and resident medians ahead of Qwen1.7B, 2026-12-09",
        "Offline completed-turn. Multilingual",
        "Shared Silero practice turns. Full language corpus measured",
    ),
    "audiocpp-qwen3": (
        "resident-compare",
        "resident-validated",
        "Qwen3-ASR 1.7B Q8_0 with Vulkan session tuning and 3 s streaming windows; slower than llama.cpp on the "
        "same model",
        "Fixed-window streaming with partial results. 31 languages",
        "Silero practice turns plus 3 s decode windows. First caption 3.2 s into speech, final 0.10 s after it",
    ),
    "parakeetcpp-v3": (
        "resident-compare",
        "resident-validated",
        "0.6B v3 Q8; Vulkan offline HTTP and Silero file VAD pass",
        "Offline multilingual. CPU/Vulkan",
        "Optional Silero downloaded and enabled in file launcher. Practice gateway uses Silero turns",
    ),
    "parakeetcpp-fluid": (
        "resident-compare",
        "resident-validated",
        "Fluid Speech Pro Q8_0; Vulkan offline HTTP and Silero file VAD pass",
        "Offline multilingual (25 European languages). CPU/Vulkan",
        "Auto language detection. Optional Silero downloaded and enabled in file launcher. Practice gateway "
        "uses Silero turns",
    ),
    "parakeetcpp-nemotron-streaming": (
        "resident-compare",
        "resident-validated",
        "Vulkan offline HTTP passes; CPU file streaming passes; installed Vulkan streaming crashes",
        "Offline Vulkan, CPU streaming passes, Vulkan streaming crashes",
        "CPU streaming uses paced C API/shared Silero. File VAD off for streaming",
    ),
}


def coverage() -> list[dict[str, str]]:
    entries = dict(PROFILES)
    for key, profile in ASR_FILE_PROFILES.items():
        if key not in entries:
            runner = "resident-compare" if profile.server_arguments is not None else "file-diagnostic"
            entries[key] = (
                runner,
                "unreviewed",
                "Configured file profile; validation status not recorded",
                "Configured file profile",
                "Not recorded",
            )
    return [
        {"engine": key, "runner": runner, "status": status, "detail": detail, "capability": capability, "vad": vad}
        for key, (runner, status, detail, capability, vad) in entries.items()
    ]


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(coverage(), indent=2))
