"""Explicit co-resident GPU policy. Standalone launches do not select it."""

import json
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.speech.both.audiocpp import server as audio_cfg
from scripts.launchers.runtime import gpu_selection
from scripts.shared.io import atomic

VAE_ARGS = ("--vae-tiling", "--vae-tile-size", "512x512")
AUDIO_SESSION_OPTIONS = {"fish_drama3": {"fish_drama3.cpu_expert_layers": 40}}


def server_exe(build: str | None = None) -> Path:
    """The sd.cpp server for the selected build. The launcher and the evidence recorders share it."""

    return base_cfg.SDCPP_BUILDS[base_cfg.SDCPP_SERVICE.build if build is None else build] / project_cfg.exe_name(
        "sd-server"
    )


def image_args(binary: Path | None = None) -> tuple[str, ...]:
    """The shared image-session flags: offloaded weights, encoder on CPU, tiled VAE."""
    device = gpu_selection.device_for_binary(binary or server_exe())
    return ("--offload-to-cpu", "--backend", f"{device.id},te=cpu", *VAE_ARGS)


def audio_config(
    source: Path, port: int, *, device_index: int | None = None, generated_dir: Path | None = None
) -> Path:
    """Derive a native server config because its CLI has no session-option override.

    the native JSON names a default index. The tracked
    adapter decides the one this launch uses
    """
    config = audio_cfg.read(source)
    config["device"] = (
        gpu_selection.discrete_index(project_cfg.AUDIOCPP_SERVER_EXE) if device_index is None else device_index
    )
    for model in config["models"]:
        options = AUDIO_SESSION_OPTIONS.get(model.get("family"))
        if options:
            model["session_options"] = {**model.get("session_options", {}), **options}
        path = Path(model["path"])
        if not path.is_absolute():
            model["path"] = str((source.parent / path).resolve())
    folder = project_cfg.component("speech/both/audiocpp").generated_dir if generated_dir is None else generated_dir
    target = folder / f"shared-{port}.json"
    atomic.write_text(target, json.dumps(config, indent=2) + "\n")
    return target
