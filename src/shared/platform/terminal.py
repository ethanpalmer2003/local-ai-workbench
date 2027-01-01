"""Visible console relaunch for long-running commands. model downloads default to it."""

import os
import subprocess
import sys

from src.config import project_config as project_cfg
from src.shared.platform import api as platform_api

ENV_VAR = "AI_VISIBLE_TERMINAL"
CHILD_ENV = "AI_VISIBLE_TERMINAL_CHILD"
FLAG = "--terminal"
NO_FLAG = "--no-terminal"


def _requested(argv: list[str], default: bool = False) -> bool:
    """Whether the caller wants a visible console, honoring explicit opt-in and opt-out."""
    if NO_FLAG in argv:
        return False
    if FLAG in argv:
        return True
    value = os.environ.get(ENV_VAR)
    if value is not None:
        return value.strip().lower() in {"1", "yes", "true"}
    return default


def _current_module() -> str | None:
    """The module name of the running `-m` entry point, when it has one."""
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    name = getattr(spec, "name", None)
    return name if isinstance(name, str) and name != "__main__" else None


def reexec_in_visible_console(module: str | None, argv: list[str], title: str, *, default: bool = False) -> int | None:
    """Open the same module in a visible console and wait for it, or return None to continue in place."""
    target = module or _current_module()
    if not target or os.environ.get(CHILD_ENV, "") == "1" or "--help" in argv or "-h" in argv:
        return None
    if platform_api.TARGET != "windows" or not _requested(argv, default):
        return None
    child_argv = [argument for argument in argv if argument not in {FLAG, NO_FLAG}]
    env = os.environ.copy()
    env.pop(ENV_VAR, None)
    env[CHILD_ENV] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    command = [sys.executable, "-u", "-m", target, *child_argv]
    print(f"[TERMINAL] opening visible console: {title}", flush=True)
    process = subprocess.Popen(command, cwd=project_cfg.BASE_DIR, env=env, **platform_api.visible_console_options())
    return process.wait()
