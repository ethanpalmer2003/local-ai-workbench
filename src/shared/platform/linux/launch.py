"""Linux launch bindings: parent-death signals, sessions and detached background runs."""

import ctypes
import os
import signal
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

__all__ = [
    "background_process_options",
    "batch_shell_prefix",
    "binary_lookup_command",
    "build_tool_bin_dir",
    "executable_version_command",
    "hidden_process_options",
    "launch_detached_build",
    "launch_options",
    "launcher_host",
    "make_executable",
    "process_kill_command",
    "set_console_title",
    "start_freehand_web",
    "visible_console_options",
]

try:
    _libc = ctypes.CDLL("libc.so.6", use_errno=True) if sys.platform != "win32" else None
except OSError:
    _libc = None


def _parent_death_signal(libc: ctypes.CDLL | None) -> None:
    """Set PR_SET_PDEATHSIG on the given libc, or do nothing when no libc is available."""
    if libc is None:
        return
    libc.prctl(1, signal.SIGKILL)
    if os.getppid() == 1:
        os._exit(1)


def _set_parent_death_signal() -> None:
    """Run in the forked child before exec. Syscall only, because other threads may hold locks."""
    _parent_death_signal(_libc)


def set_console_title(title: str) -> None:
    """Linux terminals carry no shared process-title API to update."""
    del title


def launch_options(
    argv: list[str], window_title: str, log_path: str | None, merge: bool, bound: bool
) -> tuple[list[str], dict[str, Any]]:
    """Return the launch command and Popen options for one Linux session launch."""
    del window_title, log_path
    options: dict[str, Any] = {}
    if not merge:
        options["start_new_session"] = True
    if bound:
        options["preexec_fn"] = _set_parent_death_signal
    return argv, options


def launcher_host() -> tuple[int, float] | None:
    """Linux shells are the terminal, so there is no separate launcher window to track."""
    return None


def binary_lookup_command() -> str:
    """The Linux command that resolves an executable name on PATH."""
    return "which"


def process_kill_command() -> str:
    """The Linux command that force-terminates a process by id."""
    return "kill"


def batch_shell_prefix() -> list[str]:
    """The Linux command prefix that runs a shell script."""
    return ["sh", "-c"]


def hidden_process_options() -> dict[str, Any]:
    """Linux does not open a console window for child processes."""
    return {}


def visible_console_options() -> dict[str, Any]:
    """Linux children inherit the current terminal."""
    return {}


def executable_version_command(exe: Path) -> list[str] | None:
    """Linux has no standard executable file-version query."""
    del exe
    return None


def make_executable(path: Path, mode: int | None = None) -> None:
    """Set the execute bit for a downloaded script or staged executable."""
    path.chmod((path.stat().st_mode | 0o111) if mode is None else mode)


def background_process_options() -> dict[str, Any]:
    """Start a detached background run in its own session."""
    return {"start_new_session": True}


def build_tool_bin_dir() -> Path | None:
    """Linux native builds use the toolchain already on PATH."""
    return None


def launch_detached_build(name: str, command_text: str, argv: list[str], cwd: Path, base_dir: Path) -> None:
    """Start a detached Linux build process in its own session."""
    del name, command_text, base_dir
    subprocess.Popen(argv, cwd=cwd, start_new_session=True)


FREEHAND_UNIT = "ai-workbench-freehand-web"


def start_freehand_web(cli: Path, *, env: Mapping[str, str], cwd: str, log_path: Path) -> None:
    """Start the FreeHand web daemon in its own transient systemd user service."""
    subprocess.run(["systemctl", "--user", "stop", f"{FREEHAND_UNIT}.service"], capture_output=True, check=False)
    command = [
        "systemd-run",
        "--user",
        "--quiet",
        "--unit",
        FREEHAND_UNIT,
        "--collect",
        "--property=Type=simple",
        "--property=Restart=no",
        f"--property=WorkingDirectory={cwd}",
        f"--property=StandardOutput=append:{log_path}",
        f"--property=StandardError=append:{log_path}",
    ]
    for key, value in env.items():
        command.extend(["--setenv", f"{key}={value}"])
    command.extend(["--", str(cli), "web", "--daemon"])
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        detail = lines[-1] if lines else f"exit {result.returncode}"
        raise RuntimeError(f"FreeHand web failed to start: {detail}")
