"""Ask uv whether the project's dependencies resolve for another Python version.

Resolution is the cheap half: uv reads every package's `Requires-Python` and fails naming the package
that excludes the candidate. It does not prove wheels exist for that interpreter, so `--install`
builds a throwaway environment and installs into it, which is the only answer that covers compiled
dependencies such as torch and onnxruntime.

Run from the repository root. Nothing here edits the project environment.

a resolution that fails usually names the package in one of these forms
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

from scripts.config import project_config as project_cfg

PYPROJECT = project_cfg.BASE_DIR / "pyproject.toml"
CULPRIT = ("requires-python", "Requires-Python", "does not support", "no wheels")


def _floor() -> str:
    """The declared interpreter floor, as written in pyproject."""
    declared = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    return str(declared["project"]["requires-python"])


def _resolves(version: str) -> tuple[bool, str]:
    """Whether uv can resolve the project for this version, with the message that settled it."""
    result = subprocess.run(
        ["uv", "pip", "compile", str(PYPROJECT), "--python-version", version, "--no-header", "--quiet"],
        cwd=project_cfg.BASE_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return True, f"{len(result.stdout.splitlines())} pinned lines"
    detail = (result.stderr or result.stdout).strip().splitlines()
    blocking = [line for line in detail if any(marker in line for marker in CULPRIT)]
    return False, (blocking[-1] if blocking else detail[-1] if detail else "uv failed without output")


def _installs(version: str) -> tuple[bool, str]:
    """Whether a scratch copy of the project installs on this version, which proves the wheels exist.

    The copy exists so the check cannot rewrite this repository's own `.venv`: `uv sync` acts on the project
    directory it is given, and the lock traveling with the copy keeps the pins the real environment uses.
    """
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder) / "project"
        scratch.mkdir()
        for name in ("pyproject.toml", "uv.lock"):
            source = project_cfg.BASE_DIR / name
            if source.is_file():
                shutil.copy2(source, scratch / name)
        synced = subprocess.run(
            ["uv", "sync", "--project", str(scratch), "--python", version], capture_output=True, text=True, check=False
        )
        if synced.returncode:
            detail = (synced.stderr or synced.stdout).strip().splitlines()
            return False, detail[-1] if detail else "uv sync failed without output"
    return True, "installed into a scratch copy of the project"


def _below_floor(candidate: str) -> bool:
    """Whether the candidate is older than the declared floor, which no resolution can rescue."""
    floor_parts = tuple(int(part) for part in _floor().lstrip(">=^~").split(".") if part.isdigit())
    candidate_parts = tuple(int(part) for part in candidate.split(".") if part.isdigit())
    return bool(floor_parts) and candidate_parts[: len(floor_parts)] < floor_parts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", help="candidate version, for example 3.14")
    parser.add_argument("--install", action="store_true", help="also install into a scratch environment")
    args = parser.parse_args(argv)
    candidate = args.version or f"{sys.version_info.major}.{sys.version_info.minor + 1}"
    print(f"[INFO] interpreter: {sys.version.split()[0]}; declared floor {_floor()}; candidate {candidate}")
    if _below_floor(candidate):
        print(f"[FAIL] {candidate} is below the declared floor {_floor()}; raise requires-python first")
        return 1
    ok, detail = _resolves(candidate)
    print(f"[{'OK' if ok else 'FAIL'}] resolves for {candidate}: {detail}")
    if ok and args.install:
        installed, why = _installs(candidate)
        print(f"[{'OK' if installed else 'FAIL'}] installs for {candidate}: {why}")
        ok = ok and installed
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
