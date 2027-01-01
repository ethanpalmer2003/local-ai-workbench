"""Check and update the local toolchains: npm, bun, uv and pip.

They live outside the checkout, so they stay separate from the framework catalog (global npm, the uv
binary, the scripts venv). They are versioned the same way: report what is installed against what
the registry offers, then update only what is behind. The workspace uv copy updates from its GitHub
release archive because `uv self update` refuses relocated binaries.
"""

import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import requests

from src.config import project_config as project_cfg
from src.config.shared.adoption import (
    COOLDOWN_DAYS,
    aged_npm_version,
    aged_pypi_version,
    newest_version,
    within_cooldown,
)
from src.download.frameworks.js_installs import bun_exe
from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable
from src.shared.progress import progress
from src.shared.tables import render_table

VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
TAIL = 8


@dataclass
class Toolchain:
    name: str
    installed: list[str]
    latest: Callable[[], str | None]
    update: list[str] | Callable[[], tuple[int, str]]
    targeted: Callable[[str], tuple[int, str]] | None = None


@dataclass
class Row:
    name: str
    current: str
    latest: str
    status: str


Which = Callable[[str], str | None]
CommandRunner = Callable[[list[str]], tuple[int, str]]


def _exe(name: str) -> str:
    return which_executable(name) or name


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
    except (requests.RequestException, ValueError, TypeError):
        return None
    return aged_pypi_version(payload, COOLDOWN_DAYS)


def _npm_payload(package: str) -> dict[str, object] | None:
    try:
        response = requests.get(f"https://registry.npmjs.org/{package}", timeout=15)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def _npm_latest() -> str | None:
    payload = _npm_payload("npm")
    return aged_npm_version(payload, COOLDOWN_DAYS) if payload is not None else None


def _bun_latest() -> str | None:
    """Empty delays a fresh Bun release: `bun upgrade` has no aged target argument."""
    payload = _npm_payload("bun")
    if payload is None:
        return None
    newest = newest_version(payload)
    times = payload.get("time")
    if not newest or not isinstance(times, dict):
        return None
    return "" if within_cooldown(times.get(newest), COOLDOWN_DAYS) else newest


def _uv_asset() -> str:
    machine = platform.machine().lower()
    arch = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
    if platform_api.TARGET == "windows":
        return f"uv-{arch}-pc-windows-msvc.zip"
    return f"uv-{arch}-unknown-linux-gnu.tar.gz"


def _extract_uv(archive: Path, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    name = project_cfg.exe_name("uv")
    target = folder / name
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            member = next((item for item in bundle.infolist() if Path(item.filename).name == name), None)
            if member is None:
                raise RuntimeError(f"uv archive has no {name}")
            target.write_bytes(bundle.read(member))
    else:
        with tarfile.open(archive) as bundle:
            member = next(
                (item for item in bundle.getmembers() if item.isfile() and Path(item.name).name == name), None
            )
            if member is None:
                raise RuntimeError(f"uv archive has no {name}")
            extracted = bundle.extractfile(member)
            if extracted is None:
                raise RuntimeError(f"uv archive has no {name}")
            target.write_bytes(extracted.read())
    return target


def _replace_uv(binary: Path, target: Path, *, run: CommandRunner | None = None) -> tuple[int, str]:
    runner = _run if run is None else run
    code, output = runner([str(binary), "--version"])
    if code != 0:
        return code, output
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(binary, target)
    platform_api.make_executable(target)
    return 0, output


def _download_uv(version: str, folder: Path) -> Path:
    asset = _uv_asset()
    url = f"https://github.com/astral-sh/uv/releases/download/{version}/{asset}"
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    archive = folder / asset
    archive.write_bytes(response.content)
    return _extract_uv(archive, folder)


def _update_workspace_uv(
    *, target: Path | None = None, download: Callable[[str, Path], Path] | None = None, version: str | None = None
) -> tuple[int, str]:
    version = _pypi_latest("uv") if version is None else version
    if version is None:
        return 1, "uv: latest version unavailable"
    destination = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("uv") if target is None else target
    destination.parent.mkdir(parents=True, exist_ok=True)
    fetch = _download_uv if download is None else download
    try:
        with tempfile.TemporaryDirectory(prefix=".uv-update-", dir=destination.parent) as folder:
            binary = fetch(version, Path(folder))
            return _replace_uv(binary, destination)
    except (OSError, RuntimeError, requests.RequestException, tarfile.TarError, zipfile.BadZipFile) as error:
        return 1, f"uv update failed: {error}"


def _is_workspace_uv(executable: str) -> bool:
    try:
        return Path(executable).resolve().parent == project_cfg.TOOL_BIN_DIR.resolve()
    except OSError:
        return False


def _uv_update() -> Callable[[str], tuple[int, str]]:
    executable = _exe("uv")
    if _is_workspace_uv(executable):
        return lambda version: _update_workspace_uv(version=version)
    return lambda version: _run([executable, "self", "update", version])


def _toolchains() -> list[Toolchain]:
    python = str(Path(sys.executable))
    return [
        Toolchain(
            "npm",
            [_exe("npm"), "--version"],
            _npm_latest,
            [],
            lambda version: _run([_exe("npm"), "install", "-g", f"npm@{version}"]),
        ),
        Toolchain("bun", [bun_exe(), "--version"], _bun_latest, [bun_exe(), "upgrade"]),
        Toolchain("uv", [_exe("uv"), "--version"], lambda: _pypi_latest("uv"), [], _uv_update()),
        Toolchain(
            "pip",
            [python, "-m", "pip", "--version"],
            lambda: _pypi_latest("pip"),
            [],
            lambda version: _run([python, "-m", "pip", "install", "--upgrade", f"pip=={version}"]),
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
    finder = (lambda name: which_executable(name)) if which is None else which
    runner = _run if run is None else run
    rows: list[Row] = []
    view: list[tuple[str, str, str]] = []
    for tool in _toolchains() if tools is None else tools:
        row = _row(tool, finder, runner)
        current = _version(row.current)
        raw_latest = tool.latest() if row.status == "checking" else None
        if row.status == "missing":
            view.append((row.name, "not installed", "-"))
        elif current is None:
            row.status = "unknown"
            view.append((row.name, row.current, "unavailable"))
        elif raw_latest == "":
            row.status = "current"
            view.append((row.name, row.current, "-"))
        else:
            latest = _version(raw_latest or "")
            if latest is None:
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
        if tool.targeted is not None:
            code, output = tool.targeted(row.latest)
        elif isinstance(tool.update, list):
            code, output = runner(tool.update)
        else:
            code, output = tool.update()
        if output.strip():
            print("\n".join(output.splitlines()[-TAIL:]))
        if code != 0:
            print(f"[FAIL] Status: FAILED; {row.name} update exited {code}")
            failed = True
            continue
        print(f"[INFO] Status: UPDATED {row.name} -> {row.latest}")
    return failed
