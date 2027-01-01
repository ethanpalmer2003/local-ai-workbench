"""Visible PolyStrata backend _command and launcher.

PolyStrata's server already knows how to start unloaded, unload after idle time,
and switch models on request. This module supplies those flags and the installed
framework paths. The lazy proxy opens this backend in a visible terminal on the
first real request so closing the terminal ends the loaded model.
"""

import subprocess
from pathlib import Path
from typing import Any

from src.config import launcher_base as base_cfg
from src.config import project_config as project_cfg
from src.config.coding_agent import clients as agent_clients
from src.launchers import launch_util
from src.shared.platform import api as platform_api

TAG = "polystrata"
TITLE = "PolyStrata Qwen4"
MODULE = "src.launchers.polystrata_lazy"
UNLOAD_HELPER = project_cfg.LLAMACPP_UNLOAD_HELPER


def _terminal_dir() -> Path:
    return project_cfg.component("polystrata").framework_dir / "terminal"


def _config_path() -> Path:
    return _terminal_dir() / agent_clients.POLYSTRATA_SERVICE.config_name


def log_path() -> Path:
    folder = project_cfg.TEMP_ROOT / "workbench"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "polystrata-lazy.log"


def _python_path(terminal: Path | None = None) -> Path:
    root = _terminal_dir() if terminal is None else terminal
    name = f"python{platform_api.EXECUTABLE_SUFFIX}"
    venv = root / ".venv" / platform_api.VENV_DIRECTORY_NAME / name
    bundled = root.parent / "python"
    for candidate in (venv, bundled / "bin" / name, bundled / name):
        if candidate.is_file():
            return candidate
    return venv


def _shell_command(parts: list[str]) -> str:
    return " ".join(f'"{part}"' for part in parts)


def _command(*, port: int | None = None, idle_timeout_s: int | None = None) -> list[str]:
    terminal = _terminal_dir()
    python = _python_path(terminal)
    server = terminal / "serve" / "server.py"
    config = _config_path()
    service = agent_clients.POLYSTRATA_SERVICE
    for label, path in (
        ("Python interpreter", python),
        ("server", server),
        ("config", config),
        ("unload helper", UNLOAD_HELPER),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"PolyStrata {label} was not found: {path}")
    before_load = _shell_command(
        [
            str(python),
            str(UNLOAD_HELPER),
            "--url",
            f"http://127.0.0.1:{base_cfg.LLAMACPP_SERVICE.port}/unload",
            "--wait",
            "90",
        ]
    )
    return [
        str(python),
        str(server),
        "--engine",
        "strata",
        "--config",
        str(config),
        "--port",
        str(service.port if port is None else port),
        "--lazy",
        "--idle-unload",
        str(service.idle_timeout_s if idle_timeout_s is None else idle_timeout_s),
        "--switch-on-request",
        "--before-load",
        before_load,
    ]


def launch(
    *,
    port: int | None = None,
    idle_timeout_s: int | None = None,
    log_file: str | Path | None = None,
    mode: base_cfg.ConsoleTerminalLaunchMode = base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT,
) -> subprocess.Popen[Any]:
    """Launch PolyStrata in a visible terminal for its loaded model."""
    return launch_util.launch_process(
        _command(port=port, idle_timeout_s=idle_timeout_s),
        title=TITLE,
        cwd=str(_terminal_dir()),
        mode=mode,
        log_file=str(log_path() if log_file is None else log_file),
        env={"STRATA_API_KEY": None},
    )
