"""ASR resident command catalog shared by launchers and benchmark consumers."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.launchers.speech.asr.llamacpp import cohere_asr, qwen3_asr
from scripts.launchers.speech.asr.whispercpp import server_command


def build_server_command(engine: str, port: int) -> list[str]:
    profile = ASR_FILE_PROFILES[engine]
    if profile.server_arguments is None:
        raise ValueError(f"No configured server command for {engine}")
    values = {"port": str(port), "model": str(model_cfg.path(profile.models[0])), "config": "{config}"}
    return [
        str(profile.server_executable or profile.executable),
        *(part.format_map(values) for part in profile.server_arguments),
    ]


def audio_config(engine: str, mode: str = "offline") -> dict[str, Any]:
    """ASR-only generated config. Never mutate the user's TTS server selection."""
    profile = ASR_FILE_PROFILES[engine]
    if not profile.audio_family:
        raise ValueError(f"Not an AudioCpp ASR profile: {engine}")
    model: dict[str, Any] = {
        "id": "benchmark-asr",
        "family": profile.audio_family,
        "path": str(model_cfg.path(profile.models[0])),
        "task": "asr",
        "mode": mode,
    }
    if profile.session_options:
        model["session_options"] = dict(profile.session_options)
    request = dict(profile.request_options or {})
    if mode == "streaming":
        request.update(profile.streaming_request_options or {})
    if request:
        model["default_request_options"] = request
    return {
        "host": "127.0.0.1",
        "backend": "hip" if engine.endswith("rocm") else "vulkan",
        "device": 0,
        "lazy_load": True,
        "models": [model],
    }


def clean_transcript(engine: str, text: str) -> str:
    return text.strip()


def _whisper_model() -> Path:
    return speech_cfg.WHISPERCPP_ASR.model


def _whisper_command(engine: str, port: int) -> list[str]:
    root = project_cfg.component("speech/asr/whispercpp").framework_dir
    return server_command(
        root / "vulkan-build" / project_cfg.exe_name("whisper-server"),
        _whisper_model(),
        port,
        4,
        0,
        engine == "vulkan-fa",
        "en",
    )


def profiles(
    port: int,
    *,
    qwen_command: Callable[[], list[str]] | None = None,
    cohere_command: Callable[[], list[str]] | None = None,
) -> dict[str, tuple[list[str], Path]]:
    """Gemma audio measured 2.53 s against Qwen's 0.19 s and has its own capability row, so it is.

    not re-measured
    here.
    """
    result = {
        name: (build_server_command(name, port), model_cfg.path(ASR_FILE_PROFILES[name].models[0]))
        for name in ASR_FILE_PROFILES
        if ASR_FILE_PROFILES[name].server_arguments is not None
    }
    result["whispercpp-vulkan-fa"] = (_whisper_command("vulkan-fa", port), _whisper_model())
    for key, settings, module, override in (
        ("llamacpp-qwen-1.7b", speech_cfg.QWEN3_ASR, qwen3_asr, qwen_command),
        ("llamacpp-cohere2", speech_cfg.LLAMACPP_COHERE_ASR, cohere_asr, cohere_command),
    ):
        command = module.command() if override is None else override()
        command[command.index("--port") + 1] = str(port)
        result[key] = (command, settings.model)
    return result
