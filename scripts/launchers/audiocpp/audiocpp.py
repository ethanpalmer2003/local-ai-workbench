import argparse
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.launchers.launch_util import build_cli_args, launch_process, print_ready, run_console_launcher
from scripts.launchers.runtime import shared_gpu


def launch(
    port: int | None = None,
    extra_args: list[str] | None = None,
    report_vram: bool = True,
    mode: base_cfg.ConsoleTerminalLaunchMode | None = None,
    log_file: str | None = None,
):
    port = port if port is not None else speech_cfg.AUDIOCPP_SERVICE.port
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--usage-profile", choices=profile_cfg.USAGE_PROFILES, default="standalone")
    selection, native_args = parser.parse_known_args(extra_args or [])
    server_args = {
        **base_cfg.AUDIOCPP_SERVER_ARGS,
        "config": str(paths.materialize(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]))),
        "port": port,
        "model-id": str(speech_cfg.AUDIOCPP_SERVICE.model),
    }
    if selection.usage_profile == "shared":
        server_args["config"] = str(shared_gpu.audio_config(Path(base_cfg.AUDIOCPP_SERVER_ARGS["config"]), port))
    cmd = [str(project_cfg.AUDIOCPP_SERVER_EXE), *build_cli_args(server_args), *native_args]

    proc = launch_process(
        cmd,
        title="AudioCpp Server",
        cwd=str(project_cfg.AUDIOCPP_BIN_DIR),
        kill_ports=port,
        report_vram=report_vram,
        mode=mode,
        log_file=log_file,
    )
    print_ready("audiocpp", port=port, args=cmd, config=server_args["config"])
    return proc


def main() -> None:
    run_console_launcher(launch)


if __name__ == "__main__":
    main()
