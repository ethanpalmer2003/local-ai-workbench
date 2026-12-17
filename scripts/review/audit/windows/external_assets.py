"""Inventory harness and tool assets outside the workspace, with size and activity.

Report-only. Lists user-profile installs, state, caches, shims and stock harness apps that the
AI stack uses or that an installed harness left behind, plus running harness executables outside
the workspace. Run `python -m scripts.review.audit.windows.external_assets`.
"""

import json
import os
import shutil
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import psutil

from scripts.config import project_config as project_cfg
from scripts.shared.cli import inventory_parser
from scripts.shared.io.sizes import human_size
from scripts.shared.tables import render_table

HARNESS_PROCESS_PREFIXES = (
    "opencode",
    "command code",
    "commandcode",
    "deepseek",
    "dsh",
    "claude",
    "codex",
    "strata",
    "lemonade",
    "llama-server",
    "kobold",
)
HARNESS_PROCESS_NAMES = frozenset({"pi", "pi.exe"})
STORE_APPS = (("OpenAI.Codex", "Codex store app package"), ("Claude_", "Claude store app package"))
DEPENDENCIES = (
    ("node", "Node.js runtime for JS tooling and npm fallback"),
    ("git", "Git for repository hooks and review"),
)


@dataclass(frozen=True)
class AssetSpec:
    """One workspace-external path the audit knows how to name."""

    kind: str
    purpose: str
    path: Path


@dataclass(frozen=True)
class AssetRow:
    """One existing external asset with measured size and activity."""

    kind: str
    purpose: str
    path: str
    files: int
    size: str
    size_bytes: int
    modified: str
    running: bool


@dataclass(frozen=True)
class ProcessRow:
    """One running harness process, with its executable path and command line text."""

    pid: int
    name: str
    executable: str
    command: str = ""


def _inside_workspace(path: Path, base: Path) -> bool:
    root = os.path.normcase(str(base)).rstrip("\\/") + os.sep
    return os.path.normcase(str(path)).startswith(root)


def _matches_harness(name: str) -> bool:
    lowered = name.lower()
    return lowered in HARNESS_PROCESS_NAMES or lowered.startswith(HARNESS_PROCESS_PREFIXES)


def _processes() -> list[ProcessRow]:
    found: list[ProcessRow] = []
    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            info = process.info
        except psutil.Error:
            continue
        name = str(info.get("name") or "")
        if not name or not _matches_harness(name):
            continue
        parts = info.get("cmdline") or []
        found.append(
            ProcessRow(
                pid=int(info.get("pid") or process.pid),
                name=name,
                executable=str(info.get("exe") or ""),
                command=" ".join(str(part) for part in parts),
            )
        )
    return found


def _outside_processes(processes: Sequence[ProcessRow], base: Path) -> list[ProcessRow]:
    """Harness processes whose executable lies outside the workspace."""
    outside = [
        process for process in processes if process.executable and not _inside_workspace(Path(process.executable), base)
    ]
    return sorted(outside, key=lambda process: (process.name.lower(), process.pid))


def _is_running(path: Path, processes: Sequence[ProcessRow]) -> bool:
    needle = os.path.normcase(str(path)).rstrip("\\/")
    for process in processes:
        haystack = os.path.normcase(f"{process.executable} {process.command}")
        if needle and needle in haystack:
            return True
    return False


def _store_specs(program_files: Path) -> list[AssetSpec]:
    windows_apps = program_files / "WindowsApps"
    try:
        children = sorted(windows_apps.iterdir())
    except OSError:
        return []
    found: list[AssetSpec] = []
    for prefix, purpose in STORE_APPS:
        for path in children:
            if path.name.startswith(prefix) and path.is_dir():
                found.append(AssetSpec("store app", purpose, path))
    return found


def _dependency_specs(base: Path, which: Callable[[str], str | None]) -> list[AssetSpec]:
    found: list[AssetSpec] = []
    for name, purpose in DEPENDENCIES:
        resolved = which(name)
        if not resolved:
            continue
        path = Path(resolved)
        if path.exists() and not _inside_workspace(path, base):
            found.append(AssetSpec("dependency", purpose, path))
    return found


def _specs(
    home: Path | None = None,
    base: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    program_files: Path | None = None,
) -> list[AssetSpec]:
    """Known external paths that harnesses, their updaters, indexers and caches use."""
    home = Path.home() if home is None else home
    base = project_cfg.BASE_DIR if base is None else base
    default_program_files = Path(os.environ.get("PROGRAMFILES") or Path(home.anchor) / "Program Files")
    program_root = default_program_files if program_files is None else program_files
    local = home / "AppData" / "Local"
    roaming = home / "AppData" / "Roaming"
    specs = [
        AssetSpec("app", "OpenCode Desktop install (launcher target)", local / "Programs" / "ai.opencode.desktop"),
        AssetSpec("state", "Command Code app state", roaming / "Command Code"),
        AssetSpec("state", "Command Code CLI and gate settings", home / ".commandcode"),
        AssetSpec("updater", "Command Code updater cache", local / "@commandcodedesktop-updater"),
        AssetSpec("state", "DeepSeek Harness home (profiles, bundles, sessions)", home / ".dsh"),
        AssetSpec("state", "DeepSeek Harness desktop config", roaming / "@deepseek-ai"),
        AssetSpec("updater", "DeepSeek Harness updater cache", local / "@deepseek-aidsh-desktop-updater"),
        AssetSpec("state", "Codex home (sessions, sandbox, config)", home / ".codex"),
        AssetSpec("state", "Claude Code home (settings, sessions)", home / ".claude"),
        AssetSpec("state", "Claude Code user config", home / ".claude.json"),
        AssetSpec("state", "Claude desktop data", local / "Claude"),
        AssetSpec("state", "Claude desktop data", local / "Claude-Data"),
        AssetSpec("state", "Pi legacy home", home / ".pi"),
        AssetSpec("state", "Pi Lens legacy home", home / ".pi-lens"),
        AssetSpec("state", "Oh My Pi home", home / ".omp"),
        AssetSpec("state", "Little Coder config", home / ".config" / "little-coder"),
        AssetSpec("state", "Little Coder cache", home / ".cache" / "little-coder"),
        AssetSpec("state", "NanoCoder cache", home / ".cache" / "nanocoder"),
        AssetSpec("cli", "npm global prefix (Pi, Command Code, Little Coder, Bun)", roaming / "npm"),
        AssetSpec("cli", "User CLI shims (Claude, uv, hf, indexers)", home / ".local" / "bin"),
        AssetSpec("runtime", "Bun home and install cache", home / ".bun"),
        AssetSpec("runtime", "uv package cache", local / "uv" / "cache"),
        AssetSpec("runtime", "QMD config", home / ".config" / "qmd"),
        AssetSpec("cache", "Codebase Memory call-graph cache", home / ".cache" / "codebase-memory-mcp"),
        AssetSpec("cache", "Lemonade backend cache", home / ".cache" / "lemonade"),
        AssetSpec("state", "Lemonade config", home / ".config" / "lemonade"),
        AssetSpec("state", "Lemonade app settings", roaming / "lemonade"),
        AssetSpec("state", "Lemonade app data", local / "ai.lemonadeserver.Lemonade"),
        AssetSpec("state", "Lemonade app data", local / "com.lemonade.app"),
        AssetSpec("state", "Strata settings", roaming / "Strata"),
        AssetSpec("cache", "Hugging Face CLI config", home / ".config" / "huggingface"),
        AssetSpec("engine", "Hipfire parked engine cache", home / ".hipfire"),
        AssetSpec("retired", "OpenCode pre-restart state", home / ".local" / "state" / "opencode"),
        AssetSpec("retired", "OpenCode pre-restart local app data", local / "co.anomaly.opencode"),
        AssetSpec("retired", "OpenCode pre-restart cache", local / "rune-opencode.stable"),
    ]
    for path in sorted(local.glob("cbm-daemon-*")):
        specs.append(AssetSpec("cache", "Codebase Memory daemon state", path))
    specs.extend(_store_specs(program_root))
    specs.extend(_dependency_specs(base, which))
    return specs


def _measure(path: Path, *, sizes: bool) -> tuple[int, int, float]:
    """Files, bytes and newest modification under one path. Without sizes it reads root metadata only."""
    try:
        if path.is_file():
            stat = path.stat()
            return 1, stat.st_size, stat.st_mtime
    except OSError:
        return 0, 0, 0.0
    if not path.is_dir():
        return 0, 0, 0.0
    try:
        root_time = path.stat().st_mtime
    except OSError:
        root_time = 0.0
    if not sizes:
        return 0, 0, root_time
    files = 0
    total = 0
    newest = 0.0
    for directory, _folders, names in os.walk(path):
        for name in names:
            try:
                stat = os.stat(os.path.join(directory, name))
            except OSError:
                continue
            files += 1
            total += stat.st_size
            newest = max(newest, stat.st_mtime)
    return files, total, newest or root_time


def _modified(timestamp: float) -> str:
    return "-" if not timestamp else datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


def _rows(specs: Sequence[AssetSpec], processes: Sequence[ProcessRow], *, sizes: bool = True) -> list[AssetRow]:
    rows: list[AssetRow] = []
    for spec in specs:
        path = spec.path
        if not path.exists():
            continue
        files, size_bytes, modified = _measure(path, sizes=sizes)
        rows.append(
            AssetRow(
                kind=spec.kind,
                purpose=spec.purpose,
                path=str(path),
                files=files,
                size=human_size(size_bytes) if sizes else "-",
                size_bytes=size_bytes,
                modified=_modified(modified),
                running=_is_running(path, processes),
            )
        )
    return rows


def _print(rows: Sequence[AssetRow], processes: Sequence[ProcessRow], *, sized: bool) -> None:
    if rows:
        print(
            render_table(
                [
                    [
                        row.kind,
                        "yes" if row.running else "-",
                        str(row.files),
                        row.size,
                        row.modified,
                        row.purpose,
                        row.path,
                    ]
                    for row in rows
                ],
                ("kind", "running", "files", "size", "modified", "purpose", "path"),
            )
        )
    else:
        print("[INFO] No external assets found.")
    if processes:
        print("[INFO] Running harness processes outside the workspace:")
        print(render_table([[p.name, str(p.pid), p.executable] for p in processes], ("process", "pid", "executable")))
    else:
        print("[OK] No running harness process outside the workspace.")
    parts = [f"external_assets={len(rows)}"]
    if sized:
        parts.append(f"size={human_size(sum(row.size_bytes for row in rows))}")
    parts.extend((f"running_paths={sum(1 for row in rows if row.running)}", f"outside_processes={len(processes)}"))
    print(f"\n[INFO] {' '.join(parts)}")


def main(argv: list[str] | None = None) -> int:
    args = inventory_parser(__doc__, "Skip walking each tree, for a fast list").parse_args(argv)
    base = project_cfg.BASE_DIR
    processes = _processes()
    rows = _rows(_specs(base=base), processes, sizes=not args.no_sizes)
    outside = _outside_processes(processes, base)
    if args.json:
        print(
            json.dumps(
                {"assets": [asdict(row) for row in rows], "outside_processes": [asdict(row) for row in outside]},
                indent=2,
            )
        )
        return 0
    _print(rows, outside, sized=not args.no_sizes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
