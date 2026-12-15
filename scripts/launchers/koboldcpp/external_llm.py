"""llama.cpp server for the KoboldCpp no-model UI, so chat runs on our own engine."""

import json
import subprocess
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util

ALIAS = "chat-external"


def no_model_config() -> Path:
    """KoboldCpp applies --config after the CLI, so the file itself must ask for no model."""
    data = json.loads(speech_cfg.KOBOLDCPP_SERVICE.config.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    data.update({"nomodel": True, "model": [], "model_param": ""})
    folder = project_cfg.component("shared").cache_dir / "koboldcpp"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "no-model.kcpps"
    target.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return target


def server_exe(build: str | None = None) -> Path:
    build = build or base_cfg.LLAMACPP_DEFAULT_BUILD
    exe = base_cfg.LLAMACPP_BUILDS[build].bin_dir / project_cfg.exe_name("llama-server")
    if not exe.is_file():
        raise FileNotFoundError(f"llama.cpp server not found: {exe}")
    return exe


def model_path() -> Path:
    return speech_cfg.kobold_chat_model_path()


def _matching_options() -> dict[str, object]:
    """Mirror the KoboldCpp GPU settings so a comparison isolates the engine, not the offload."""

    overrides = dict(speech_cfg.KOBOLDCPP_MODEL_KCPPS_OVERRIDES.get(speech_cfg.KOBOLDCPP_SERVICE.model) or {})
    overrides.update(speech_cfg.KOBOLDCPP_MODEL_SHARED_ARGS.get(speech_cfg.KOBOLDCPP_SERVICE.model) or {})
    return {
        "gpulayers": overrides.get("gpulayers", 99),
        "quantkv": speech_cfg.KOBOLDCPP_KCPPS_ARGS.get("quantkv"),
        "contextsize": speech_cfg.KOBOLDCPP_KCPPS_ARGS.get("contextsize"),
    }


SAMPLER_FLAGS = {
    "temperature": "--temperature",
    "top_p": "--top-p",
    "repeat_penalty": "--repeat-penalty",
    "presence_penalty": "--presence-penalty",
    "frequency_penalty": "--frequency-penalty",
}


def _sampler_defaults() -> list[str]:
    """Server-side sampler defaults for the served model. An explicit request value still wins."""
    flags: list[str] = []
    for key, value in speech_cfg.MODEL_SAMPLER_DEFAULTS.get(speech_cfg.KOBOLDCPP_SERVICE.model, {}).items():
        if key not in SAMPLER_FLAGS:
            raise ValueError(f"Unknown sampler default {key!r} for {speech_cfg.KOBOLDCPP_SERVICE.model}")
        flags += [SAMPLER_FLAGS[key], str(value)]
    return flags


def _reasoning_defaults() -> list[str]:
    """Match the native arm's reasoning setting, so a no-model launch thinks no more than a loaded one.

    The Kobold config keeps reasoning off. Llama-server needs both switches to honor it, the same pair
    the practice arm sends. A request that asks for reasoning still gets it.
    """
    effort = str(speech_cfg.KOBOLDCPP_KCPPS_ARGS.get("reasoningeffort") or "").strip().lower()
    if effort in ("none", "off"):
        return ["--reasoning", "off", "--chat-template-kwargs", '{"enable_thinking":false}']
    return []


def _command(build: str | None = None) -> list[str]:
    """KoboldCpp's quantkv applies to K and V alike.

    carries the client's sampling and chat template, so Lite's settings still apply

    Chat turns rewrite early context. Checkpoint reuse keeps most of the prefix
    """
    options = _matching_options()
    command = [
        str(server_exe(build)),
        "-m",
        str(model_path()),
        "--alias",
        ALIAS,
        "-c",
        str(options["contextsize"]),
        "-ngl",
        str(options["gpulayers"]),
        "-fa",
        "on",
    ]
    if options["quantkv"]:
        command += ["--cache-type-k", str(options["quantkv"]), "--cache-type-v", str(options["quantkv"])]
    command += _sampler_defaults()
    command += _reasoning_defaults()
    return command + [
        "--jinja",
        "--parallel",
        "1",
        "--cache-reuse",
        "256",
        "--host",
        str(base_cfg.LLAMACPP_SERVICE.listen_ip),
        "--port",
        str(base_cfg.LLAMACPP_SERVICE.internal_port),
    ]


def base_url() -> str:
    """the backend sits on the +1 slot, so the public port keeps its usual proxy meaning."""
    return f"http://{base_cfg.LLAMACPP_SERVICE.listen_ip}:{base_cfg.LLAMACPP_SERVICE.internal_port}/v1"


def start(log_file: Path) -> subprocess.Popen[Any]:
    return launch_util.launch_process(
        _command(),
        title="llama.cpp (Kobold no-model)",
        cwd=str(server_exe().parent),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log_file),
        report_vram=True,
        kill_ports=int(base_cfg.LLAMACPP_SERVICE.internal_port),
    )
