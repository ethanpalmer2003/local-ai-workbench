"""Check and update the local toolchains: npm, bun, uv and pip.

They live outside the checkout, so they stay separate from the framework catalog (global npm, the uv
binary, the scripts venv). They are versioned the same way: report what is installed against what
the registry offers, then update only what is behind.
"""

import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import requests

from scripts.download.frameworks.js_installs import bun_exe
from scripts.shared.progress import progress
from scripts.shared.tables import render_table

VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
TAIL = 8


@dataclass
class Toolchain:
    name: str
    installed: list[str]
    latest: Callable[[], str | None]
    update: list[str]


@dataclass
class Row:
    name: str
    current: str
    latest: str
    status: str


Which = Callable[[str], str | None]
CommandRunner = Callable[[list[str]], tuple[int, str]]


def _exe(name: str) -> str:
    return shutil.which(name) or name


def _run(command: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def _version(text: str) -> tuple[int, ...] | None:
    match = VERSION.search(text)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def _pypi_latest(package: str) -> str | None:
    try:
        response = requests.get(f"https://pypi.org/pypi/{package}/json", timeout=15)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        return str(payload["info"]["version"])
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None


def _npm_latest() -> str | None:
    code, output = _run([_exe("npm"), "view", "npm", "version"])
    return output.strip().splitlines()[-1] if code == 0 and output.strip() else None


def _bun_latest() -> str | None:
    try:
        response = requests.get("https://registry.npmjs.org/bun/latest", timeout=15)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        return str(payload["version"])
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return None


def _toolchains() -> list[Toolchain]:
    python = str(Path(sys.executable))
    return [
        Toolchain("npm", [_exe("npm"), "--version"], _npm_latest, [_exe("npm"), "install", "-g", "npm@latest"]),
        Toolchain("bun", [bun_exe(), "--version"], _bun_latest, [bun_exe(), "upgrade"]),
        Toolchain("uv", [_exe("uv"), "--version"], lambda: _pypi_latest("uv"), [_exe("uv"), "self", "update"]),
        Toolchain(
            "pip",
            [python, "-m", "pip", "--version"],
            lambda: _pypi_latest("pip"),
            [python, "-m", "pip", "install", "--upgrade", "pip"],
        ),
    ]


def _row(tool: Toolchain, which: Which, run: CommandRunner) -> Row:
    first = tool.installed[0]
    if which(first) is None and not Path(first).is_file():
        return Row(tool.name, "-", "-", "missing")
    code, output = run(tool.installed)
    current = _version(output)
    if code != 0 or current is None:
        return Row(tool.name, "-", "-", "unknown")
    return Row(tool.name, ".".join(map(str, current)), "", "checking")


def check(
    *, tools: Sequence[Toolchain] | None = None, which: Which | None = None, run: CommandRunner | None = None
) -> list[Row]:
    print("\n=== TOOLCHAINS ===")
    finder = (lambda name: shutil.which(name)) if which is None else which
    runner = _run if run is None else run
    rows: list[Row] = []
    view: list[tuple[str, str, str]] = []
    for tool in _toolchains() if tools is None else tools:
        row = _row(tool, finder, runner)
        current = _version(row.current)
        latest = _version(tool.latest() or "") if row.status == "checking" else None
        if row.status == "missing":
            view.append((row.name, "not installed", "-"))
        elif current is None or latest is None:
            row.status = "unknown"
            view.append((row.name, row.current, "unavailable"))
        else:
            row.latest = ".".join(map(str, latest))
            row.status = "available" if latest > current else "current"
            view.append((row.name, row.current, row.latest if row.status == "available" else "-"))
        rows.append(row)
    print(render_table(view, ("tool", "current", "latest")))
    return rows


def apply(rows: list[Row], *, tools: Sequence[Toolchain] | None = None, run: CommandRunner | None = None) -> bool:
    selected = [row for row in rows if row.status == "available"]
    if not selected:
        return False
    print("\n=== UPDATING TOOLCHAINS ===")
    failed = False
    runner = _run if run is None else run
    by_name = {tool.name: tool for tool in (_toolchains() if tools is None else tools)}
    for row in progress(selected, "updating toolchain"):
        tool = by_name[row.name]
        code, output = runner(tool.update)
        if output.strip():
            print("\n".join(output.splitlines()[-TAIL:]))
        if code != 0:
            print(f"[FAIL] Status: FAILED; {row.name} update exited {code}")
            failed = True
            continue
        print(f"[INFO] Status: UPDATED {row.name} -> {row.latest}")
    return failed
