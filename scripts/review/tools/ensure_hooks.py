"""Install any missing pre-commit hook types so a fresh clone gates its first commit.

Hook files are per-clone state, not tracked files, so each hook type must be installed once per
clone. This runs at pre-commit, before git reaches the later stages, and installs whichever of
the configured types are absent. land.py calls the same check before committing, which also
covers a clone where no hook is installed yet.
"""

import subprocess
import sys
from collections.abc import Callable, Collection
from pathlib import Path

from scripts.config import project_config as project_cfg

HOOK_TYPES = ("pre-commit", "prepare-commit-msg", "commit-msg", "pre-push", "post-commit")


def _missing_hooks(existing: Collection[str]) -> list[str]:
    """The configured hook types absent from `existing` hook file names."""
    return [hook_type for hook_type in HOOK_TYPES if hook_type not in existing]


def _hooks_dir() -> Path:
    """The directory git reads hooks from, resolved the same way git resolves it."""
    result = subprocess.run(["git", "rev-parse", "--git-path", "hooks"], capture_output=True, text=True, check=True)
    path = Path(result.stdout.strip())
    return path if path.is_absolute() else project_cfg.BASE_DIR / path


def _install(hook_type: str) -> bool:
    """Install one hook type with the project pre-commit binary. Best effort: a missing binary warns."""
    checker = project_cfg.VENV_BIN_DIR / project_cfg.exe_name("pre-commit")
    if not checker.is_file():
        print(f"[WARN] pre-commit binary missing; cannot install the {hook_type} hook")
        return False
    result = subprocess.run(
        [str(checker), "install", "--install-hooks", "--hook-type", hook_type],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        print(f"[WARN] installing the {hook_type} hook failed: {result.stderr.strip().splitlines()[:1]}")
        return False
    print(f"[OK] Installed the {hook_type} hook")
    return True


def _ensure_hooks(directory: Path | None = None, install: Callable[[str], bool] = _install) -> list[str]:
    """Install every configured hook type missing from `directory`. Returns the types installed."""
    path = directory if directory is not None else _hooks_dir()
    existing = {entry.name for entry in path.iterdir()} if path.is_dir() else set()
    return [hook_type for hook_type in _missing_hooks(existing) if install(hook_type)]


def main(argv: list[str] | None = None) -> int:
    _ensure_hooks()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
