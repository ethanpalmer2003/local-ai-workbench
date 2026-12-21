import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from threading import Thread
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.launchers.launch_util import port_listening, prepare_service_port, print_settings, trigger_preload
from scripts.launchers.proxy_restart import OwnedBackendLifecycle, ProxyRestartController, reload_proxy_configuration
from scripts.launchers.proxy_util import run_json_proxy
from scripts.launchers.runtime.browser import open_browser
from scripts.launchers.sdcpp import server as sdcpp
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready, wait_ready

__all__ = ["launch_proxy", "load_model", "main", "transform"]

TRANSFORM_PATHS = frozenset({"/v1/images/generations"})


def transform(payload: dict[str, object], *, lora_folder: Path | None = None) -> dict[str, object]:
    """internal marker, never forwarded upstream.

    fill in any generation params the request left out (or left null)
    OpenAI image requests only accept size. Sampling controls use the native extension.
    """
    payload.pop("_skip_save", None)

    model = payload.get("model")
    if not model or str(model) not in speech_cfg.SDCPP_PROXY_ACCEPTED_MODELS:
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
    if str(payload["model"]) == "nova3d-q4" and "<sd_cpp_extra_args>" not in str(payload["prompt"]):
        native = {key: payload[key] for key in ("negative_prompt", "clip_skip", "seed")}
        native["sample_params"] = {
            "sample_method": payload["sampler_name"],
            "sample_steps": payload["steps"],
            "guidance": {"txt_cfg": payload["cfg_scale"]},
        }
        payload["prompt"] = f"{payload['prompt']} <sd_cpp_extra_args>{json.dumps(native)}</sd_cpp_extra_args>"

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
