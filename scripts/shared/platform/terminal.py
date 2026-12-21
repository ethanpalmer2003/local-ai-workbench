"""Optional visible console relaunch for long-running commands."""

import os
import subprocess
import sys

from scripts.config import project_config as project_cfg
from scripts.shared.platform import api as platform_api

ENV_VAR = "AI_VISIBLE_TERMINAL"
FLAG = "--terminal"


def _requested(argv: list[str]) -> bool:
    """Whether the caller asked for a visible console by flag or environment variable."""
    if FLAG in argv:
        return True
    return os.environ.get(ENV_VAR, "").strip().lower() in {"1", "yes", "true"}


def _current_module() -> str | None:
    """The module name of the running `-m` entry point, when it has one."""
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    name = getattr(spec, "name", None)
    return name if isinstance(name, str) and name != "__main__" else None


def reexec_in_visible_console(module: str | None, argv: list[str], title: str) -> int | None:
    """Open the same module in a visible console and wait for it, or return None to continue in place."""
    target = module or _current_module()
    if not target or not _requested(argv) or "--help" in argv or "-h" in argv:
        return None
    if platform_api.TARGET != "windows":
        return None
    child_argv = [argument for argument in argv if argument != FLAG]
    env = os.environ.copy()
    env.pop(ENV_VAR, None)
    env["PYTHONUNBUFFERED"] = "1"
    command = [sys.executable, "-u", "-m", target, *child_argv]
    print(f"[TERMINAL] opening visible console: {title}", flush=True)
    process = subprocess.Popen(command, cwd=project_cfg.BASE_DIR, env=env, **platform_api.visible_console_options())
    return process.wait()
