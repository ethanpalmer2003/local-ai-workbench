"""Sync the checkout virtual environment with uv.lock through uv."""

import argparse
import subprocess
import sys
from collections.abc import Sequence

from src.config.shared.adoption import exclude_newer_days
from src.shared.platform.executables import which_executable

UV_ARGS = ("sync", "--frozen", "--group", "dev", "--exclude-newer", exclude_newer_days())


def _install_hooks() -> None:
    """Install missing pre-commit hook types for this clone after the environment is ready."""
    result = subprocess.run([sys.executable, "-m", "src.review.tools.ensure_hooks"], check=False)
    if result.returncode != 0:
        print(f"[WARN] hook installation exited {result.returncode}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run uv sync with the checked-in arguments and report whether the environment matches."""
    parser = argparse.ArgumentParser(description=__doc__)
    _, extra = parser.parse_known_args(list(sys.argv[1:] if argv is None else argv))
    uv = which_executable("uv")
    if uv is None:
        print("[FAIL] uv not found on PATH")
        return 2
    result = subprocess.run([uv, *UV_ARGS, *extra], check=False)
    if result.returncode != 0:
        print(f"[FAIL] uv sync exited {result.returncode}")
    else:
        print("[OK] .venv matches uv.lock")
        _install_hooks()
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
