"""External AudioCpp TTS server startup and environment for any installed speech model."""

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.runtime import gpu_selection
from scripts.shared.io import atomic


def audio_command(
    port: int,
    spec: dict[str, Any],
    config_path: Path | None = None,
    backend: str = "cpu",
    *,
    device_fn: Callable[[Path], gpu_selection.Device] | None = None,
) -> list[str]:
    """Start AudioCpp for one TTS model. The caller covers which model that is.

    the native server takes an ordinal, resolved from
    the tracked adapter name at launch
    """
    path = config_path or project_cfg.component("speech/both/audiocpp").generated_dir / (
        f"tts-{port}.json" if backend == "cpu" else f"tts-{backend}-{port}.json"
    )
    config = {
        "host": "127.0.0.1",
        "port": port,
        "backend": backend,
        "threads": speech_cfg.AUDIOCPP_SPEECH.threads,
        "lazy_load": True,
        "models": [spec],
    }
    if backend != "cpu":
        resolve = gpu_selection.device_for_binary if device_fn is None else device_fn
        config["device"] = resolve(project_cfg.AUDIOCPP_SERVER_EXE).index
    atomic.write_text(path, json.dumps(config, indent=2) + "\n")
    return [str(project_cfg.AUDIOCPP_SERVER_EXE), "--config", str(path), "--model-id", str(spec["id"])]


def audio_environment() -> dict[str, str]:
    """The process environment the server needs: its linked eSpeak NG and MeCab frontends."""
    return {
        **os.environ,
        "AUDIOCPP_ESPEAK_LIBRARY": str(speech_cfg.AUDIOCPP_SPEECH.espeak_dir / "libespeak-ng.dll"),
        "AUDIOCPP_ESPEAK_DATA": str(speech_cfg.AUDIOCPP_SPEECH.espeak_dir / "espeak-ng-data"),
        "AUDIOCPP_MECAB_LIBRARY": str(speech_cfg.AUDIOCPP_SPEECH.mecab_library),
    }
