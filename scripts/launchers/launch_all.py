"""
- Launch and monitor the configured service stack.
"""

import argparse
import time
from collections.abc import Callable
from pathlib import Path
from subprocess import Popen
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import polystrata_proxy
from scripts.launchers.launch_util import launch_module, launch_process
from scripts.launchers.llamacpp import llamacpp, llamacpp_proxy
from scripts.launchers.speech.both.audiocpp import audiocpp
from scripts.shared.platform import api as platform_api


def _open_webui_env(data_dir: Path) -> dict[str, str]:
    """Keep Open WebUI local-only and stop its RAG embedding model downloads."""
    return {
        "DATA_DIR": str(data_dir),
        "OFFLINE_MODE": "true",
        "HF_HUB_OFFLINE": "1",
        "EMBEDDING_MODEL_AUTO_UPDATE": "false",
        "RAG_EMBEDDING_MODEL_AUTO_UPDATE": "false",
    }


def _launch_open_webui() -> Popen[Any]:
    """Start the optional Open WebUI chat front end with its own persisted data."""
    data_dir = project_cfg.OPEN_WEBUI_DATA_DIR
    data_dir.mkdir(parents=True, exist_ok=True)
    exe = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("open-webui")
    return launch_process(
        [str(exe), "serve", "--host", base_cfg.OPEN_WEBUI.listen_ip, "--port", str(base_cfg.OPEN_WEBUI.port)],
        "Open WebUI",
        cwd=str(data_dir),
        env=_open_webui_env(data_dir),
    )


def service_launches(
    include_disabled: bool = False, include_kobold: bool = False
) -> dict[str, tuple[str, Callable[[], Any]]]:
    """service id -> (title, launch) for the current config. The one owner of module choice.

    - Services with enabled=False stay out of the all-stack launch unless include_disabled names them
      for an on-demand action
    - include_kobold adds the supervised KoboldCpp profile for the workbench's on-demand start
    - In PROXY mode the proxy module covers the raw server (it spawns it
      internally). SERVER mode launches the raw binary directly.

    sdcpp.main() covers the SDCPP_OUT_DIR decision (raw server vs
      saving proxy)
    Spawning the module keeps that decision in one place
    """
    services: dict[str, tuple[str, Callable[[], Any]]] = {}

    if base_cfg.LLAMACPP_SERVICE.mode == base_cfg.ServiceMode.PROXY:
        services["llamacpp"] = (
            "LlamaCpp Proxy",
            lambda: launch_module(
                llamacpp_proxy.MODULE, llamacpp_proxy.TITLE, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE
            ),
        )
    else:
        services["llamacpp"] = ("llama.cpp", llamacpp.launch)

    if speech_cfg.AUDIOCPP_SERVICE.enabled or include_disabled:
        if speech_cfg.AUDIOCPP_SERVICE.mode == base_cfg.ServiceMode.SERVER:
            services["audiocpp"] = ("audio.cpp", audiocpp.launch)
        elif speech_cfg.AUDIOCPP_SERVICE.mode == base_cfg.ServiceMode.PROXY:
            services["audiocpp"] = (
                "AudioCpp Proxy",
                lambda: launch_module("scripts.launchers.speech.both.audiocpp.audiocpp_proxy", "AudioCpp Proxy"),
            )

    if base_cfg.SDCPP_SERVICE.enabled or include_disabled:
        if base_cfg.SDCPP_SERVICE.mode == base_cfg.ServiceMode.SERVER:
            services["sdcpp"] = (
                "SdCpp Server",
                lambda: launch_module("scripts.launchers.sdcpp.server", "SdCpp Server"),
            )
        elif base_cfg.SDCPP_SERVICE.mode == base_cfg.ServiceMode.PROXY:
            services["sdcpp"] = ("SdCpp Proxy", lambda: launch_module("scripts.launchers.sdcpp.proxy", "SdCpp Proxy"))

    services["polystrata"] = (
        "PolyStrata Proxy",
        lambda: launch_module(
            polystrata_proxy.MODULE, polystrata_proxy.TITLE, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE
        ),
    )

    comfyui_launcher = project_cfg.BAT_DIR / "windows/browser/comfyui/launch_comfyui.bat"
    services["comfyui"] = (
        "ComfyUI",
        lambda: launch_process(
            [*platform_api.batch_shell_prefix(), str(comfyui_launcher)], "ComfyUI", cwd=str(project_cfg.BASE_DIR)
        ),
    )

    if include_kobold:
        services["koboldcpp"] = ("KoboldCpp", lambda: launch_module("scripts.launchers.koboldcpp.kobold", "KoboldCpp"))

    if include_disabled:
        services["openwebui"] = ("Open WebUI", _launch_open_webui)

    return services


def _stack_services() -> list[tuple[str, Callable[[], Any]]]:
    """Launch order for the current config, as (title, launch) pairs."""
    return list(service_launches().values())


def main() -> None:
    processes: list[tuple[str, Popen[Any]]] = []

    try:
        for name, launch in _stack_services():
            print(f"[INFO] Starting {name}...")
            process = launch()
            if not isinstance(process, Popen):
                raise TypeError(f"{name} launcher did not return a subprocess")
            processes.append((name, process))

        print("[INFO] All processes started in separate windows.")
        while processes:
            time.sleep(2)
            processes = [(name, p) for name, p in processes if p.poll() is None]
    except KeyboardInterrupt:
        print("\n[INFO] Stopped watching. Child processes will be terminated.")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    main()
