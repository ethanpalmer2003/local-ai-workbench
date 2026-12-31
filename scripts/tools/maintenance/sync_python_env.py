"""Sync the checkout virtual environment with uv.lock through uv."""

import argparse
import shutil
import subprocess
import sys
from collections.abc import Sequence

UV_ARGS = ("sync", "--frozen", "--group", "dev", "--exclude-newer", "3 days")


def main(argv: Sequence[str] | None = None) -> int:
    """Run uv sync with the checked-in arguments and report whether the environment matches."""
    parser = argparse.ArgumentParser(description=__doc__)
    _, extra = parser.parse_known_args(list(sys.argv[1:] if argv is None else argv))
    uv = shutil.which("uv")
    if uv is None:
        print("[FAIL] uv not found on PATH")
        return 2
    result = subprocess.run([uv, *UV_ARGS, *extra], check=False)
    if result.returncode != 0:
        print(f"[FAIL] uv sync exited {result.returncode}")
    else:
        print("[OK] .venv matches uv.lock")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
