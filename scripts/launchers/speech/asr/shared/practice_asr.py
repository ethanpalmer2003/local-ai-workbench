"""Selectable ASR profiles. Separate from TTS configuration to keep adapters acyclic."""

from pathlib import Path
from typing import Any

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as models
from scripts.launchers.speech.asr import selector

LABELS = {
    profile_cfg.AsrStartupEngine.COHERE: ("AudioCpp", "Cohere Transcribe 2.0"),
    profile_cfg.AsrStartupEngine.AUDIOCPP: ("AudioCpp", "Nemotron 3.5 Streaming 0.6B"),
    profile_cfg.AsrStartupEngine.NEMO: ("NeMo-Speech.cpp", "Nemotron 3.5 Streaming 0.6B"),
    profile_cfg.AsrStartupEngine.PARAKEET_STREAM: ("parakeet.cpp (CPU streaming)", "Nemotron 3.5 Streaming 0.6B"),
    profile_cfg.AsrStartupEngine.PARAKEET_V3: ("parakeet.cpp (Vulkan)", "Parakeet TDT v3 0.6B"),
    profile_cfg.AsrStartupEngine.PARAKEET_FLUID: ("parakeet.cpp (Vulkan)", "Fluid Speech Pro 0.6B"),
    profile_cfg.AsrStartupEngine.SPEECHCPP: ("speech.cpp", "Qwen3-ASR 0.6B"),
    profile_cfg.AsrStartupEngine.WHISPER_VULKAN: ("whisper.cpp", "Whisper large-v3-turbo Q5"),
    profile_cfg.AsrStartupEngine.QWEN3_ASR: ("llama.cpp", "Qwen3-ASR 1.7B"),
    profile_cfg.AsrStartupEngine.QWEN3_AUDIOCPP: ("AudioCpp", "Qwen3-ASR 1.7B"),
    profile_cfg.AsrStartupEngine.GEMMA_AUDIO: ("llama.cpp", "Gemma 4 E4B audio"),
}


def definitions() -> list[dict[str, str]]:
    rows = [
        {"id": engine.value, "framework": framework, "label": label} for engine, (framework, label) in LABELS.items()
    ]
    return sorted(rows, key=lambda row: (row["label"].casefold(), row["framework"].casefold()))


def asr_options() -> list[dict[str, Any]]:
    """Lightweight ASR labels, frameworks and model-file availability for UI rows. no launcher probing."""
    rows = []
    for row in definitions():
        engine = profile_cfg.AsrStartupEngine(row["id"])
        rows.append(
            {
                "id": row["id"],
                "label": row["label"],
                "framework": row["framework"],
                "available": selector.model(engine).is_file(),
            }
        )
    return sorted(rows, key=lambda row: (row["framework"].casefold(), row["label"].casefold(), row["id"]))


def asr_models() -> list[dict[str, Any]]:

    rows = []
    for engine, (framework, label) in LABELS.items():
        path = selector.model(engine)
        key = next((model.label for model in models.MODELS if model.path == path), None)
        try:
            command = selector.backend(engine).command()
        except (OSError, RuntimeError):
            command = None
        required = [path] if command is None else [path, Path(command[0])]
        if command is not None and "--mmproj" in command:
            required.append(Path(command[command.index("--mmproj") + 1]))
        if engine == profile_cfg.AsrStartupEngine.PARAKEET_STREAM:
            required.append(speech_cfg.PARAKEETCPP_STREAM_LIBRARY)
        available = command is not None and all(item.is_file() for item in required)
        rows.append(
            {
                "id": engine.value,
                "engine": engine.value,
                "framework": framework,
                "label": label,
                "model_id": key,
                "port": selector.port(engine),
                "available": available,
                "reason": "" if available else "Model or framework is not installed",
            }
        )
    return sorted(rows, key=lambda row: (row["framework"].casefold(), row["label"].casefold(), row["id"]))
