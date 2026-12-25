"""Build the Windows FreeHand Desktop app from its managed source checkout."""

import argparse
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from scripts.config.coding_agent import clients as agent_settings


def _npm_cli() -> tuple[str, Path]:
    node = shutil.which("node")
    if not node:
        raise FileNotFoundError("Node.js not found on PATH; FreeHand Desktop needs Node 22.12 or newer")
    npm = Path(node).parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
    if not npm.is_file():
        raise FileNotFoundError(f"npm CLI not found beside Node at {npm}")
    return node, npm


def _build(
    source: Path | None = None, *, runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> Path:
    """Sync the source environment, install desktop dependencies and build the unpacked Electron app."""
    client = agent_settings.FREEHAND_CLIENT
    root = client.framework_dir if source is None else source
    desktop = root / "desktop"
    if not (root / "pyproject.toml").is_file() or not (desktop / "package.json").is_file():
        raise FileNotFoundError(f"FreeHand source checkout missing at {root}")
    uv = shutil.which("uv")
    if not uv:
        raise FileNotFoundError("uv not found on PATH")
    node, npm = _npm_cli()
    env = os.environ.copy()
    env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    steps = (
        ([uv, "sync", "--locked", "--python", "3.12"], root),
        ([node, str(npm), "ci", "--no-audit", "--no-fund"], desktop),
        ([node, str(npm), "run", "app"], desktop),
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
