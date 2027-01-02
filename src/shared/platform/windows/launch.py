"""Windows 11 console launch, detached build windows and background process flags."""

import ctypes
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import psutil

from src.shared.platform.windows import paths as windows_paths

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


def set_console_title(title: str) -> None:
    """Set the shared console title once and ignore later server changes."""
    if hasattr(ctypes, "windll"):
        ctypes.windll.kernel32.SetConsoleTitleW(title)


def _powershell_launch_cmd(cmd: list[str], title: str, log_file: str | None) -> list[str]:
    quoted = " ".join("'" + part.replace("'", "''") + "'" for part in cmd)
    title_literal = "'" + title.replace("'", "''") + "'"
    ps_command = f"$Host.UI.RawUI.WindowTitle = {title_literal}; Write-Host {title_literal}; & {quoted}"
    if log_file:
        log_literal = "'" + log_file.replace("'", "''") + "'"
        ps_command += f" 2>&1 | Tee-Object -FilePath {log_literal}"
    return ["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_command]


def launch_options(
    cmd: list[str], title: str, log_file: str | None, merge: bool, bound: bool
) -> tuple[list[str], dict[str, Any]]:
    """Return the launch command and Popen options for one Windows console launch."""
    del bound
    new_console = not merge
    launch_cmd = _powershell_launch_cmd(cmd, title, log_file) if new_console else cmd
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if new_console else 0
    return launch_cmd, {"creationflags": flags}


def launcher_host() -> tuple[int, float] | None:
    """The dedicated cmd /c window hosting this process, when the launcher has one."""
    current = psutil.Process()
    try:
        while True:
            parent = current.parent()
            if parent is None or parent.pid == current.pid:
                return None
            name = parent.name().lower()
            cmdline = [part.lower() for part in parent.cmdline() or []]
            if name in {"cmd", "cmd.exe"}:
                if "/c" not in cmdline:
                    return None
                return int(parent.pid), float(parent.create_time())
            if name not in {"python", "python.exe", "pythonw", "pythonw.exe"}:
                return None
            current = parent
    except (psutil.Error, OSError):
        return None


def binary_lookup_command() -> str:
    """The Windows command that resolves an executable name on PATH."""
    return "where.exe"


def process_kill_command() -> str:
    """The Windows command that force-terminates a process by id."""
    return "taskkill"


def batch_shell_prefix() -> list[str]:
    """The Windows command prefix that runs a batch script."""
    return ["cmd.exe", "/c"]


def hidden_process_options() -> dict[str, Any]:
    """Run a captured helper without opening a console window."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


def visible_console_options() -> dict[str, Any]:
    """Open a separate visible console window for an interactive child process."""
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE}


def executable_version_command(exe: Path) -> list[str] | None:
    """The PowerShell query that reads an executable file version."""
    quoted = exe.as_posix().replace("'", "''")
    return ["powershell", "-NoProfile", "-Command", f"(Get-Item -LiteralPath '{quoted}').VersionInfo.FileVersion"]


def make_executable(path: Path, mode: int | None = None) -> None:
    """Windows installs carry their own launchability, so no chmod is needed."""
    del path, mode


def background_process_options() -> dict[str, Any]:
    """Hide the console window and lead a new process group for a detached background run."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}


def build_tool_bin_dir() -> Path | None:
    """The Windows SDK bin directory carrying mt.exe, prepended to native build PATH."""
    return windows_paths.tool_paths().rc_exe.parent


def launch_detached_build(name: str, command_text: str, argv: list[str], cwd: Path, base_dir: Path) -> None:
    """Open a new Windows build terminal so a detached build keeps its diagnostics visible."""
    del argv
    titled = f"title {base_dir.as_posix()} build: {name} && echo [BUILD] {name} && {command_text}"
    subprocess.Popen(["cmd.exe", "/k", titled], cwd=cwd, creationflags=subprocess.CREATE_NEW_CONSOLE)


def start_freehand_web(cli: Path, *, env: Mapping[str, str], cwd: str, log_path: Path) -> None:
    """Start the detached FreeHand web daemon through its own background launcher."""
    _ = log_path
    result = subprocess.run(
        [str(cli), "web", "--background", "--json"],
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        detail = lines[-1] if lines else "no output"
        raise RuntimeError(f"FreeHand web failed to start: {detail}")
