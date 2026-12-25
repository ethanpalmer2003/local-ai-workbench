"""Launch OpenCode Desktop with its state rooted under C:\\AI."""

import argparse
import contextlib
import ctypes
import os
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg

ROOT = project_cfg.OPENCODE_RUNTIME_DIR
TOOLS = project_cfg.TOOL_RUNTIME_DIR


def _show_error(message: str) -> None:
    print(message)
    with contextlib.suppress(Exception):
        ctypes.windll.user32.MessageBoxW(0, message, "OpenCode launcher", 0x10)


def opencode_executable(local_app_data: Path | None = None) -> Path:
    """The managed catalog install when present, otherwise the legacy per-user app."""
    managed = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-desktop")
    if managed.is_file():
        return managed
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    root = local if local_app_data is None else local_app_data
    return root / "Programs" / "ai.opencode.desktop" / project_cfg.exe_name("opencode-desktop")


def launch_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The OpenCode environment, keeping app state separate from shared tooling and model data."""
    env = os.environ.copy()
    if extra:
        env.update(extra)
    env.update(
        {
            "XDG_CONFIG_HOME": str(ROOT / "config"),
            "XDG_DATA_HOME": str(ROOT / "data"),
            "XDG_STATE_HOME": str(ROOT / "state"),
            "XDG_CACHE_HOME": str(ROOT / "cache"),
            "APPDATA": str(ROOT / "desktop" / "appdata"),
            "LOCALAPPDATA": str(ROOT / "localappdata"),
            "UV_CACHE_DIR": str(project_cfg.TOOL_UV_DIR / "cache"),
            "UV_PYTHON_INSTALL_DIR": str(project_cfg.TOOL_UV_DIR / "python"),
            "UV_TOOL_DIR": str(project_cfg.TOOL_UV_TOOLS_DIR),
            "UV_TOOL_BIN_DIR": str(project_cfg.TOOL_BIN_DIR),
            "BUN_INSTALL": str(project_cfg.TOOL_BUN_DIR),
            "BUN_INSTALL_CACHE_DIR": str(project_cfg.TOOL_BUN_CACHE_DIR),
            "BUN_RUNTIME_TRANSPILER_CACHE_PATH": str(project_cfg.TOOL_BUN_TRANSPILER_DIR),
            "PATH": os.pathsep.join((str(project_cfg.TOOL_BIN_DIR), str(ROOT / "bin"), env.get("PATH", ""))),
            "TEMP": str(ROOT / "temp"),
            "TMP": str(ROOT / "temp"),
            "TMPDIR": str(ROOT / "temp"),
        }
    )
    return env


def main(argv: list[str] | None = None, *, extra_env: dict[str, str] | None = None) -> int:
    """Create the workspace folders and start OpenCode Desktop with its rooted environment."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    for folder in (
        ROOT / "config",
        ROOT / "data",
        ROOT / "state",
        ROOT / "cache",
        ROOT / "temp",
        ROOT / "localappdata",
        project_cfg.TOOL_UV_DIR / "cache",
        project_cfg.TOOL_UV_DIR / "python",
        project_cfg.TOOL_UV_TOOLS_DIR,
        project_cfg.TOOL_BUN_CACHE_DIR,
        project_cfg.TOOL_BUN_TRANSPILER_DIR,
        project_cfg.QMD_MODELS_DIR,
    ):
        folder.mkdir(parents=True, exist_ok=True)
    exe = opencode_executable()
    if not exe.is_file():
        _show_error(f"OpenCode executable not found: {exe}")
        return 1
    subprocess.Popen([str(exe)], cwd=str(exe.parent), env=launch_environment(extra_env), close_fds=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
