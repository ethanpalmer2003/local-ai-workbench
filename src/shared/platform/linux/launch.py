"""Linux launch bindings: parent-death signals, sessions and detached background runs."""

import ctypes
import os
import signal
import subprocess
import sys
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
