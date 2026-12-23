import argparse
import base64
import os
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.launch_util import (
    build_cli_args,
    launch_process,
    prepare_service_port,
    print_ready,
    run_console_launcher,
)
from scripts.launchers.proxy_util import run_json_proxy
from scripts.launchers.runtime import shared_gpu
from scripts.shared.image_formats import webp_bytes
from scripts.shared.io import atomic


def build_dir(build: str | None = None) -> Path:
    return base_cfg.SDCPP_BUILDS[base_cfg.SDCPP_SERVICE.build if build is None else build]


def _server_env(build: str, directory: Path) -> dict[str, str]:
    """PATH for one build. The ROCm zip loads its HIP maths libraries from the shared runtime."""
    paths = [str(directory)]
    if build == "rocm":
        paths.append(str(project_cfg.ROCM_SDK_BIN_DIR))
    return {"PATH": os.pathsep.join([*paths, os.environ.get("PATH", "")])}


def launch(
    port: int | None = None,
    extra_args: list[str] | None = None,
    mode: base_cfg.ConsoleTerminalLaunchMode | None = None,
    load_model_on_start: bool = True,
    log_file: str | None = None,
    *,
    launch_process_fn: Callable[..., Any] | None = None,
    service: base_cfg.SdcppStartupRequestServiceSettings | None = None,
    image_args_fn: Callable[[Path], tuple[str, ...]] | None = None,
):
    selected = base_cfg.SDCPP_SERVICE if service is None else service
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--build", choices=tuple(base_cfg.SDCPP_BUILDS), default=selected.build)
    parser.add_argument("--model-profile", choices=tuple(base_cfg.SDCPP_MODELS), default=selected.model)
    parser.add_argument("--usage-profile", choices=profile_cfg.USAGE_PROFILES, default="standalone")
    selection, native_args = parser.parse_known_args(extra_args or [])
    selected.model = selection.model_profile
    directory = build_dir(selection.build)
    server_exe = str(directory / project_cfg.exe_name("sd-server"))
    if selection.usage_profile == "shared":
        image_args = shared_gpu.image_args if image_args_fn is None else image_args_fn
        native_args = [*image_args(Path(server_exe)), *native_args]
    port = port if port is not None else selected.port

    server_opts = {**base_cfg.SDCPP_SERVER_ARGS, "listen-ip": selected.listen_ip, "listen-port": port}
    if load_model_on_start:
        model_args = base_cfg.SDCPP_MODEL_ARGS.get(selection.model_profile)
        if model_args:
            server_opts.pop("m", None)
            server_opts.update(model_args)
        else:
            server_opts["m"] = base_cfg.SDCPP_MODELS[selection.model_profile]
    else:
        server_opts.pop("m", None)
    args = build_cli_args(server_opts)

    cmd = [server_exe, *args, *native_args]

    launch_fn = launch_process if launch_process_fn is None else launch_process_fn
    proc = launch_fn(
        cmd,
        title="SdCpp Server",
        cwd=str(directory),
        kill_ports=port,
        report_vram=True,
        mode=mode,
        log_file=log_file,
        env=_server_env(selection.build, directory),
    )

    print_ready("sdcpp", port=port, args=cmd, model_profile=selection.model_profile)
    return proc


def save_generated_images(
    response: dict[str, object],
    request: dict[str, object],
    *,
    output_dir: Path | str | None = None,
    save_outputs: bool | None = None,
) -> None:
    """Proxy on_response hook.

    - write returned images to speech_cfg.SDCPP_OUTPUT_DIR when SDCPP_SAVE_OUTPUTS is set. Saved files are converted
    to WebP.
    """
    enabled = speech_cfg.SDCPP_SAVE_OUTPUTS if save_outputs is None else save_outputs
    if not enabled or request.get("_skip_save"):
        return
    data = response.get("data")
    if not isinstance(data, list):
        return

    profile = str(request.get("model") or "")
    if profile not in base_cfg.SDCPP_MODEL_KEYS:
        profile = str(base_cfg.SDCPP_SERVICE.model)
    elif profile != str(base_cfg.SDCPP_SERVICE.model):
        print(
            f"[sdcpp] request model {profile} but backend loaded {base_cfg.SDCPP_SERVICE.model};"
            " generating with the loaded model"
        )
    out_dir = (
        Path(speech_cfg.SDCPP_OUTPUT_DIR if output_dir is None else output_dir) / base_cfg.SDCPP_MODEL_KEYS[profile]
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    for i, item in enumerate(data):
        b64 = item.get("b64_json") if isinstance(item, dict) else None
        if not isinstance(b64, str):
            continue
        raw = base64.b64decode(b64)
        path = out_dir / f"sdcpp_{stamp}_{i}.webp"
        atomic.write_bytes(path, webp_bytes(raw))
        print(f"[sdcpp] saved {path.name}")


def _run_saving_proxy(extra_args: list[str] | None = None) -> None:
    """Pass-through proxy for standalone mode when SDCPP_OUT_DIR is set.

    - the raw server moves to the internal port: the proxy re-serves the public port untouched, writing each
    generated image to SDCPP_OUT_DIR, because the raw binary has no output option of its own to hook.
    """
    port = base_cfg.SDCPP_SERVICE.port
    internal_port = base_cfg.SDCPP_SERVICE.internal_port
    prepare_service_port(port, "SdCpp Server")
    launch(port=internal_port, extra_args=extra_args, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE)

    run_json_proxy(
        base_cfg.SDCPP_SERVICE, f"http://127.0.0.1:{internal_port}", tag="sdcpp", on_response=save_generated_images
    )


def main() -> None:
    if speech_cfg.SDCPP_SAVE_OUTPUTS:
        _run_saving_proxy(extra_args=sys.argv[1:])
        return

    run_console_launcher(launch)


if __name__ == "__main__":
    main()
