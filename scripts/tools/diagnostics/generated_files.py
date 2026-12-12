"""Count generated files by owner: ours, and app-written state.

Generated means written by running something, not authored. Two owners stay separate so buildup is
judged against the right pruner. `ours` is everything derived from this repository and its runs:
content our code writes (tracked generated pages, run evidence, state, workspace output, whatever
our tools moved to trash) plus tool output derived from our tree (graph indexes, bytecode, caches),
whose classes keep a tool label so their regenerable nature stays visible. `app` is state a
third-party program writes for itself into our tree (the relocated Strata desktop state and
coding-client sessions). Weights, installs and the venv are downloads and third-party trees, not
generated files.
"""

import argparse
import os
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.trash import trash_root
from scripts.shared.file_sets import tracked_files

BASE = project_cfg.BASE_DIR
STATE_REL = project_cfg.STATE_DIR.relative_to(BASE).parts
TEST_REL = project_cfg.TEST_OUTPUT_DIR.relative_to(BASE).parts
BENCH_REL = project_cfg.BENCHMARK_OUTPUT_DIR.relative_to(BASE).parts
OUTPUT_REL = project_cfg.OUTPUT_DIR.relative_to(BASE).parts
TRASH_REL = trash_root().relative_to(BASE).parts
GRAPH_REL = project_cfg.GRAPHIFY_OUT_DIR.relative_to(BASE).parts
ROOTS = (
    project_cfg.RUNS_DIR,
    project_cfg.BENCHMARK_OUTPUT_DIR,
    project_cfg.OUTPUT_DIR,
    trash_root(),
    project_cfg.GRAPHIFY_OUT_DIR,
)
SOURCE_EXCLUDED = {".venv", "frameworks", "data", "trash", ".git", "node_modules", "runs"}
PREFIX_BUCKETS: tuple[tuple[tuple[str, ...], tuple[str, str]], ...] = (
    (STATE_REL + ("strata",), ("Strata desktop app state", "app")),
    (STATE_REL + ("coding_agent",), ("coding-client sessions", "app")),
    (STATE_REL + ("cache",), ("tool caches", "ours")),
    (TEST_REL, ("test evidence", "ours")),
    (BENCH_REL + ("removed",), ("benchmark evidence (removed models)", "ours")),
    (BENCH_REL, ("benchmark evidence", "ours")),
    (OUTPUT_REL, ("workspace output", "ours")),
    (TRASH_REL, ("trash (moved by our tools, awaiting expiry)", "ours")),
    (GRAPH_REL, ("graphify index", "ours")),
)


def bucket(relative: Path) -> tuple[str, str]:
    """The (class, owner) one generated file belongs to, from its path under the repository root."""
    parts = relative.parts
    if not parts:
        return ("(root)", "ours")
    for prefix, value in PREFIX_BUCKETS:
        if parts[: len(prefix)] == prefix:
            return value
    if parts[: len(STATE_REL)] == STATE_REL and len(parts) > len(STATE_REL):
        return (parts[len(STATE_REL)], "ours")
    return (parts[0], "ours")


def summarize(counts: dict[tuple[str, str], int]) -> list[str]:
    """Per-class lines plus one total per owner, deterministic in name order."""
    lines = []
    totals: dict[str, int] = {}
    for (label, owner), files in sorted(counts.items()):
        if files:
            lines.append(f"{label}: {files} files [{owner}]")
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


def _walk_counts() -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    for root in ROOTS:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for filename in filenames:
                try:
                    relative = (Path(dirpath) / filename).relative_to(BASE)
                except ValueError:
                    continue
                key = bucket(relative)
                counts[key] = counts.get(key, 0) + 1
    pycache = ("__pycache__ (Python bytecode)", "ours")
    for dirpath, dirnames, _filenames in os.walk(BASE):
        dirnames[:] = [d for d in dirnames if d not in SOURCE_EXCLUDED]
        if "__pycache__" in dirnames:
            cache = Path(dirpath) / "__pycache__"
            counts[pycache] = counts.get(pycache, 0) + sum(1 for item in cache.iterdir() if item.is_file())
            dirnames.remove("__pycache__")
    tracked = _tracked_generated()
    if tracked:
        key = ("tracked generated pages", "ours")
        counts[key] = counts.get(key, 0) + tracked
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    for line in summarize(_walk_counts()):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
