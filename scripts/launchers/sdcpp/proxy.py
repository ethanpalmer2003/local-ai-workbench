import argparse
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Thread
from typing import Any

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import speaker_profiles
from scripts.launchers.launch_util import port_listening, prepare_service_port, print_settings, trigger_preload
from scripts.launchers.proxy_restart import OwnedBackendLifecycle, ProxyRestartController, reload_proxy_configuration
from scripts.launchers.proxy_util import run_json_proxy
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.sdcpp import server as sdcpp
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready, wait_ready

__all__ = ["launch_proxy", "load_model", "main", "transform"]

TRANSFORM_PATHS = frozenset({"/v1/images/generations"})

FIELD_MAP = {
    "steps": ("sample_params", "sample_steps"),
    "cfg_scale": ("sample_params", "guidance", "txt_cfg"),
    "sampler_name": ("sample_params", "sample_method"),
    "scheduler": ("sample_params", "scheduler"),
    "seed": ("seed",),
    "clip_skip": ("clip_skip",),
    "negative_prompt": ("negative_prompt",),
}

CAPABILITY_TTL_SECONDS = 60.0
_CAP_CACHE: dict[str, Any] = {"at": 0.0, "support": None}


def _fetch_capabilities_json() -> dict[str, Any] | None:
    """The backend's advertised capabilities, or None when it cannot be reached."""
    url = f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.internal_port}/sdcpp/v1/capabilities"
    try:
        payload = requests.get(url, timeout=2).json()
    except (requests.RequestException, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _supported_fields(node: object, prefix: str = "") -> set[str]:
    """Every dotted field path in a capabilities defaults tree."""
    fields: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            fields.add(path)
            fields.update(_supported_fields(value, path))
    return fields


def _capabilities() -> tuple[set[str], set[str], set[str]] | None:
    """Supported native fields, samplers and schedulers from the backend, cached briefly."""
    now = time.monotonic()
    if _CAP_CACHE["support"] is not None and now - float(_CAP_CACHE["at"]) < CAPABILITY_TTL_SECONDS:
        return _CAP_CACHE["support"]
    payload = _fetch_capabilities_json()
    if payload is None:
        return None
    defaults = payload.get("defaults")
    samplers = payload.get("samplers")
    schedulers = payload.get("schedulers")
    support = (
        _supported_fields(defaults) if isinstance(defaults, dict) else set(),
        {str(name) for name in samplers} if isinstance(samplers, list) else set(),
        {str(name) for name in schedulers} if isinstance(schedulers, list) else set(),
    )
    _CAP_CACHE.update(at=now, support=support)
    return support


def _pack_native(payload: dict[str, object]) -> dict[str, Any]:
    """The native extension fields for whichever sampling options the request actually set."""
    native: dict[str, Any] = {}
    for field, path in FIELD_MAP.items():
        value = payload.get(field)
        if value is None:
            continue
        node = native
        for part in path[:-1]:
            node = node.setdefault(part, {})
        node[path[-1]] = value
    return native


def _drop_value(node: dict[str, Any], key: str, allowed: set[str], label: str) -> None:
    """Drop one packed value the backend does not advertise, naming it in the log."""
    value = node.get(key)
    if value is not None and allowed and str(value) not in allowed:
        print(f"[sdcpp-proxy] {label} {value} not supported by backend; dropped")
        node.pop(key, None)


def _drop_fields(native: dict[str, Any], fields: set[str]) -> None:
    """Drop packed fields whose native path the backend does not advertise."""
    for path in FIELD_MAP.values():
        dotted = ".".join(path)
        if dotted in fields:
            continue
        node: Any = native
        for part in path[:-1]:
            node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, dict) and path[-1] in node:
            print(f"[sdcpp-proxy] option {dotted} not supported by backend; dropped")
            node.pop(path[-1], None)


def _drop_unsupported(native: dict[str, Any]) -> dict[str, Any]:
    """Drop packed fields the backend does not advertise, saying so instead of dropping silently."""
    support = _capabilities()
    if support is None:
        return native
    fields, samplers, schedulers = support
    _drop_fields(native, fields)
    sample_params = native.get("sample_params")
    if isinstance(sample_params, dict):
        _drop_value(sample_params, "sample_method", samplers, "sampler")
        _drop_value(sample_params, "scheduler", schedulers, "scheduler")
        guidance = sample_params.get("guidance")
        if isinstance(guidance, dict) and not guidance:
            sample_params.pop("guidance", None)
        if not sample_params:
            native.pop("sample_params", None)
    return native


LORA_TAG = re.compile(r"<lora:([^:>]+)(?::([0-9.eE+-]+))?>")


def _structured_loras(payload_loras: object, prompt: str, folder: Path | None) -> tuple[str, list[dict[str, object]]]:
    """Native lora entries from the loras field and prompt tags, plus the prompt without tags.

    Server APIs do not parse prompt tags. the structured lora field is the only path that applies.
    """
    directory = folder or base_cfg.SDCPP_LORA_DIR
    entries: dict[str, dict[str, object]] = {}
    rows = speaker_profiles.lora_rows(payload_loras, folder=folder)
    validated = {row["file"] for row in rows}
    raw_items = payload_loras if isinstance(payload_loras, list) else [payload_loras] if payload_loras else []
    for item in raw_items:
        name = item.get("file") if isinstance(item, dict) else item if isinstance(item, str) else None
        if isinstance(name, str) and name not in validated:
            print(f"[sdcpp-proxy] LoRA not installed, dropped: {name}")
    for row in rows:
        entries[row["file"]] = {"path": (directory / row["file"]).as_posix(), "multiplier": row["weight"]}

    def _tag(match: re.Match[str]) -> str:
        name = match.group(1).strip()
        filename = name if name.endswith(".safetensors") else f"{name}.safetensors"
        path = (directory / filename).as_posix()
        entries.setdefault(filename, {"path": path, "multiplier": float(match.group(2)) if match.group(2) else 1.0})
        return ""

    clean = LORA_TAG.sub(_tag, prompt)
    while clean.startswith(","):
        clean = clean[1:].lstrip()
    return clean.strip(), list(entries.values())


def _pack_prompt(payload: dict[str, object], loras: object, lora_folder: Path | None) -> str:
    """Prompt with sampling and LoRA fields packed into the native extension block."""
    native = _drop_unsupported(_pack_native(payload))
    clean_prompt, lora_entries = _structured_loras(loras, str(payload["prompt"]), lora_folder)
    if lora_entries:
        native["lora"] = lora_entries
    if native:
        return f"{clean_prompt} <sd_cpp_extra_args>{json.dumps(native)}</sd_cpp_extra_args>"
    return clean_prompt


def transform(payload: dict[str, object], *, lora_folder: Path | None = None) -> dict[str, object]:
    """internal marker, never forwarded upstream.

    fill in any generation params the request left out (or left null)
    OpenAI image requests only accept size. Sampling controls use the native extension.
    """
    payload.pop("_skip_save", None)

    model = payload.get("model")
    if not model or str(model) not in speech_cfg.SDCPP_PROXY_ACCEPTED_MODELS:
        if model:
            print(f"[sdcpp-proxy] model {model} not accepted; using {base_cfg.SDCPP_SERVICE.model}")
        payload["model"] = str(base_cfg.SDCPP_SERVICE.model)

    prompt = payload.get("prompt")
    if prompt is not None and not isinstance(prompt, str):
        raise ValueError("prompt must be a string")
    loras = payload.pop("loras", None)
    if str(payload["model"]) == "nova3d-q4":
        payload["prompt"] = speech_cfg.SDCPP_PROXY_PROMPT.build(prompt, loras, lora_folder=lora_folder)
        print(f"[sdcpp-proxy] wrapped prompt: {payload['prompt'][:100]}...")
        for key, value in speech_cfg.SDCPP_REQUEST_DEFAULTS.items():
            if key not in payload or payload[key] is None:
                payload[key] = value
    else:
        payload["prompt"] = prompt or ""

    if not payload.get("size") and payload.get("width") and payload.get("height"):
        payload["size"] = f"{payload['width']}x{payload['height']}"
    if payload.get("steps") is None and "steps" not in base_cfg.SDCPP_MODEL_ARGS.get(str(payload["model"]), {}):
        payload["steps"] = 1
        print(f"[sdcpp-proxy] no steps default for {payload['model']}; packing 1-step sentinel")
    if "<sd_cpp_extra_args>" not in str(payload["prompt"]):
        payload["prompt"] = _pack_prompt(payload, loras, lora_folder)

    return payload


def _trigger_sdcpp_preload(
    force: bool = False, background: bool = True, *, trigger: Callable[..., None] | None = None
) -> None:
    """warmup image, don't write it to SDCPP_OUT_DIR."""
    send = trigger_preload if trigger is None else trigger
    send(
        enabled=True if force else base_cfg.SDCPP_SERVICE.warmup,
        tag="sdcpp",
        ready_url=ready_url("sdcpp", base_cfg.SDCPP_SERVICE.internal_port),
        url=f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}/v1/images/generations",
        payload={
            "prompt": " ",
            "width": 256,
            "height": 256,
            "steps": 1,
            "response_format": "b64_json",
            "_skip_save": True,
        },
        background=background,
    )


def load_model(*, port_open: Callable[[int], bool] | None = None, trigger: Callable[..., None] | None = None) -> None:
    """Load the configured image model and wait for the one-step warmup to finish."""
    ready = port_listening if port_open is None else port_open
    if not ready(base_cfg.SDCPP_SERVICE.port):
        raise RuntimeError("sd.cpp proxy is not listening; start it first")
    _trigger_sdcpp_preload(force=True, background=False, trigger=trigger)


def _open_test_page(process: subprocess.Popen[Any] | None = None) -> None:
    url = f"http://127.0.0.1:{base_cfg.SDCPP_SERVICE.port}/"
    try:
        wait_ready(lambda: http_ready(url, strict=True), 120, label="sdcpp test page", process=process, interval=1)
    except TimeoutError:
        print(f"[sdcpp-proxy] test page not ready after 120s; open {url} once startup finishes")
        return
    open_browser(url)


def launch_proxy(
    extra_args: list[str] | None = None,
    open_test: bool = False,
    *,
    prepare_port: Callable[[int, str], None] | None = None,
    launch_backend: Callable[..., Any] | None = None,
    preload: Callable[[], None] | None = None,
    run_proxy: Callable[..., None] | None = None,
) -> None:
    port = base_cfg.SDCPP_SERVICE.port
    internal_port = base_cfg.SDCPP_SERVICE.internal_port
    prepare = prepare_service_port if prepare_port is None else prepare_port
    launch = sdcpp.launch if launch_backend is None else launch_backend
    warmup = _trigger_sdcpp_preload if preload is None else preload
    serve = run_json_proxy if run_proxy is None else run_proxy
    prepare(port, "SdCpp Proxy")
    print_settings("sdcpp-proxy", "request defaults", speech_cfg.SDCPP_REQUEST_DEFAULTS)
    print_settings("sdcpp-proxy", "prompt", speech_cfg.SDCPP_PROXY_PROMPT)
    forwarded = list(sys.argv[1:] if extra_args is None else extra_args)
    if "--usage-profile" not in forwarded:
        forwarded = [*forwarded, "--usage-profile", "shared"]
    process = launch(port=internal_port, extra_args=forwarded, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE)

    warmup()

    upstream = f"http://127.0.0.1:{internal_port}"
    service = base_cfg.SDCPP_SERVICE
    lifecycle = OwnedBackendLifecycle(
        process,
        lambda: launch(port=internal_port, extra_args=forwarded, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE),
        ready_url("sdcpp", internal_port),
        lambda: None,
    )
    controller = ProxyRestartController(
        {"backend": lifecycle.restart, "proxy": lambda: reload_proxy_configuration(service, "SDCPP_SERVICE")},
        {
            "backend": [Path(base_cfg.__file__), Path(speech_cfg.__file__)],
            "proxy": [Path(base_cfg.__file__), Path(speech_cfg.__file__)],
        },
    )
    if open_test:
        Thread(target=_open_test_page, args=(process,), daemon=True).start()
    serve(
        service,
        upstream,
        transform=transform,
        on_response=sdcpp.save_generated_images,
        tag="sdcpp-proxy",
        restart_controller=controller,
        transform_paths=TRANSFORM_PATHS,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open-test", action="store_true", help="Open the sd.cpp image test page when ready")
    args, forwarded = parser.parse_known_args()
    launch_proxy(extra_args=forwarded, open_test=args.open_test)


if __name__ == "__main__":
    main()
