"""Build the Windows FreeHand Desktop app from its managed source checkout."""

import argparse
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from src.config.coding_agent import clients as agent_settings
from src.config.coding_agent import freehand_patch
from src.shared.platform.executables import which_executable


def _bun() -> str:
    bun = which_executable("bun")
    if not bun:
        raise FileNotFoundError("Bun not found on PATH; FreeHand Desktop builds run on Bun")
    return bun


def _build(
    source: Path | None = None, *, runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> Path:
    """Sync the source environment, install desktop dependencies and build the unpacked Electron app."""
    client = agent_settings.FREEHAND_CLIENT
    root = client.framework_dir if source is None else source
    desktop = root / "desktop"
    if not (root / "pyproject.toml").is_file() or not (desktop / "package.json").is_file():
        raise FileNotFoundError(f"FreeHand source checkout missing at {root}")
    freehand_patch.ensure_web_resume(root)
    freehand_patch.ensure_web_timeouts(root)
    freehand_patch.ensure_prompt_hook(root)
    freehand_patch.ensure_window_mode(root)
    uv = which_executable("uv")
    if not uv:
        raise FileNotFoundError("uv not found on PATH")
    bun = _bun()
    env = os.environ.copy()
    steps = (
        ([uv, "sync", "--locked", "--python", "3.12"], root),
        ([bun, "install"], desktop),
        ([bun, "scripts/bundle-cli.js"], desktop),
        ([bun, "scripts/dev-app.js"], desktop),
    )
    for command, cwd in steps:
        print(f"[BUILD] {subprocess.list2cmdline(command)} (cwd {cwd})", flush=True)
        runner(command, cwd=cwd, env=env, check=True)
    executable = root / client.exe.relative_to(client.framework_dir)
    if not executable.is_file():
        raise RuntimeError(f"FreeHand Desktop build did not produce {executable}")
    print(f"[OK] {executable}", flush=True)
    return executable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="build the unpacked desktop app and bundled CLI")
    args = parser.parse_args(argv)
    if args.build:
        _build()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
