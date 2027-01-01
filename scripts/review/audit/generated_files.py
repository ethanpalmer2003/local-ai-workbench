"""Count generated files by owner: ours, and app-written state."""

import argparse
import os
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.trash import trash_root
from scripts.shared.file_sets import tracked_files

BASE = project_cfg.BASE_DIR


def _logical_path(path: Path) -> Path:
    """A repository-relative path, aliasing an external data root as data."""
    try:
        return path.relative_to(BASE)
    except ValueError:
        pass
    try:
        return Path("data") / path.relative_to(project_cfg.DATA_DIR)
    except ValueError:
        return Path("data") / path.name


STATE_REL = _logical_path(project_cfg.STATE_DIR).parts
FRAMEWORK_STATE_REL = _logical_path(project_cfg.FRAMEWORK_STATE_DIR).parts
SHARED_STATE_REL = _logical_path(project_cfg.SHARED_STATE_ROOT).parts
CACHE_REL = _logical_path(project_cfg.CACHE_DIR).parts
TEST_REL = _logical_path(project_cfg.TEST_OUTPUT_DIR).parts
BENCH_REL = _logical_path(project_cfg.BENCHMARK_OUTPUT_DIR).parts
OUTPUT_REL = _logical_path(project_cfg.OUTPUT_DIR).parts
TRASH_REL = _logical_path(trash_root()).parts
GRAPH_REL = _logical_path(project_cfg.GRAPHIFY_OUT_DIR).parts
ROOTS = (
    project_cfg.RUNS_DIR,
    project_cfg.BENCHMARK_OUTPUT_DIR,
    project_cfg.OUTPUT_DIR,
    trash_root(),
    project_cfg.GRAPHIFY_OUT_DIR,
)
SOURCE_EXCLUDED = {".venv", "frameworks", "data", "trash", ".git", "node_modules", "runs"}
PREFIX_BUCKETS: tuple[tuple[tuple[str, ...], tuple[str, str]], ...] = (
    (
        FRAMEWORK_STATE_REL + ("strata", "desktop", "components", "control"),
        ("Strata control packages (all versions)", "app"),
    ),
    (FRAMEWORK_STATE_REL + ("strata", "desktop", "components", "shapes"), ("Strata shape engines", "app")),
    (FRAMEWORK_STATE_REL + ("strata", "desktop", "components", "engine"), ("Strata generic engine", "app")),
    (FRAMEWORK_STATE_REL + ("strata", "desktop", "components"), ("Strata component staging and other", "app")),
    (FRAMEWORK_STATE_REL + ("strata", "desktop"), ("Strata desktop other", "app")),
    (FRAMEWORK_STATE_REL + ("strata", "webview"), ("Strata webview cache", "app")),
    (FRAMEWORK_STATE_REL + ("strata",), ("Strata app config and logs", "app")),
    (FRAMEWORK_STATE_REL + ("coding_agent", "pi"), ("Pi client state and sessions", "app")),
    (FRAMEWORK_STATE_REL + ("coding_agent",), ("other coding-client state", "app")),
    (CACHE_REL, ("tool caches", "ours")),
    (TEST_REL, ("test evidence", "ours")),
    (BENCH_REL + ("removed",), ("benchmark evidence (removed models)", "ours")),
    (BENCH_REL, ("benchmark evidence", "ours")),
    (OUTPUT_REL, ("workspace output", "ours")),
    (TRASH_REL, ("trash (moved by our tools, awaiting expiry)", "ours")),
    (GRAPH_REL + ("cache",), ("graphify analysis cache", "ours")),
    (GRAPH_REL + ("wiki",), ("graphify wiki", "ours")),
    (GRAPH_REL, ("graphify index files", "ours")),
)


def _bucket(relative: Path) -> tuple[str, str]:
    """The (class, owner) one generated file belongs to, from its path under the repository root."""
    parts = relative.parts
    if not parts:
        return ("(root)", "ours")
    for prefix, value in PREFIX_BUCKETS:
        if parts[: len(prefix)] == prefix:
            return value
    if parts[: len(STATE_REL)] == STATE_REL and len(parts) > len(STATE_REL):
        return (parts[len(STATE_REL)], "ours")
    if parts[: len(FRAMEWORK_STATE_REL)] == FRAMEWORK_STATE_REL and len(parts) > len(FRAMEWORK_STATE_REL):
        return (parts[len(FRAMEWORK_STATE_REL)], "app")
    if parts[: len(SHARED_STATE_REL)] == SHARED_STATE_REL and len(parts) > len(SHARED_STATE_REL):
        return (parts[len(SHARED_STATE_REL)], "ours")
    return (parts[0], "ours")


def _summarize(counts: dict[tuple[str, str], tuple[int, int]]) -> list[str]:
    """Per-class lines (files and MiB) plus one total per owner, deterministic in name order."""
    lines = []
    totals: dict[str, int] = {}
    for (label, owner), (files, size) in sorted(counts.items()):
        if files:
            lines.append(f"{label}: {files} files, {size / 1024 / 1024:.1f} MiB [{owner}]")
            totals[owner] = totals.get(owner, 0) + files
    for owner in sorted(totals):
        lines.append(f"total {owner}: {totals[owner]}")
    lines.append(f"total generated: {sum(totals.values())}")
    return lines


def _tracked_generated() -> int:
    try:
        return sum(1 for path in tracked_files() if "GENERATED-" in path.name or path.name == "ids.py")
    except Exception:
        return 0


def _add(counts: dict[tuple[str, str], tuple[int, int]], key: tuple[str, str], size: int) -> None:
    files, total = counts.get(key, (0, 0))
    counts[key] = (files + 1, total + size)


def _count_root(root: Path, counts: dict[tuple[str, str], tuple[int, int]]) -> None:
    if not root.is_dir():
        return
    for dirpath, _dirnames, filenames in os.walk(root):
        for filename in filenames:
            path = Path(dirpath) / filename
            try:
                relative = _logical_path(path)
                size = path.stat().st_size
            except OSError:
                continue
            _add(counts, _bucket(relative), size)


def _count_pycache(counts: dict[tuple[str, str], tuple[int, int]]) -> None:
    key = ("__pycache__ (Python bytecode)", "ours")
    for dirpath, dirnames, _filenames in os.walk(BASE):
        dirnames[:] = [d for d in dirnames if d not in SOURCE_EXCLUDED]
        if "__pycache__" not in dirnames:
            continue
        cache = Path(dirpath) / "__pycache__"
        for item in cache.iterdir():
            if item.is_file():
                try:
                    _add(counts, key, item.stat().st_size)
                except OSError:
                    continue
        dirnames.remove("__pycache__")


def _walk_counts() -> dict[tuple[str, str], tuple[int, int]]:
    counts: dict[tuple[str, str], tuple[int, int]] = {}
    for root in ROOTS:
        _count_root(root, counts)
    _count_pycache(counts)
    tracked = _tracked_generated()
    if tracked:
        key = ("tracked generated pages", "ours")
        files, total = counts.get(key, (0, 0))
        counts[key] = (files + tracked, total)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    for line in _summarize(_walk_counts()):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
