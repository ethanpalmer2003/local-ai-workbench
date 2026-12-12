"""Count generated files by owner: ours, app-written state, and tool output.

Generated means written by running something, not authored. Three owners stay separate so buildup
is judged against the right pruner: `ours` is content this repository's code writes (tracked
generated pages, run evidence, state, workspace output, trash it moved), `app` is state a
third-party program writes into our tree (the Strata desktop state relocated under `runs/state`,
coding-client sessions), and `tool` is tool-internal output (graph indexes, `__pycache__`, caches).
Weights, installs and `.venv` are downloads and third-party trees, not generated files, and stay out.
"""

import argparse
import os
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import tracked_files

ROOTS = ("runs", "data/benchmarks", "data/output", "trash", "graphify-out")
SOURCE_EXCLUDED = {".venv", "frameworks", "data", "trash", ".git", "node_modules", "runs"}


PREFIX_BUCKETS: tuple[tuple[tuple[str, ...], tuple[str, str]], ...] = (
    (("runs", "state", "strata"), ("state/strata (Strata desktop app)", "app")),
    (("runs", "state", "coding_agent"), ("state/coding_agent (client sessions)", "app")),
    (("runs", "state", "cache"), ("state/cache (tool caches)", "tool")),
    (("runs", "tests"), ("test evidence", "ours")),
    (("data", "benchmarks", "removed"), ("benchmark evidence (removed models)", "ours")),
    (("data", "benchmarks"), ("benchmark evidence", "ours")),
    (("data", "output"), ("workspace output", "ours")),
    (("trash",), ("trash (moved by our tools, awaiting expiry)", "ours")),
    (("graphify-out",), ("graphify index", "tool")),
)


def bucket(relative: Path) -> tuple[str, str]:
    """The (class, owner) one generated file belongs to, from its path under the repository root."""
    parts = relative.parts
    for prefix, value in PREFIX_BUCKETS:
        if parts[: len(prefix)] == prefix:
            return value
    if parts[:2] == ("runs", "state") and len(parts) > 2:
        return (f"state/{parts[2]}", "ours")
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
    base = project_cfg.BASE_DIR
    for name in ROOTS:
        root = base / name
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for filename in filenames:
                relative = (Path(dirpath) / filename).relative_to(base)
                key = bucket(relative)
                counts[key] = counts.get(key, 0) + 1
    pycache = ("__pycache__ (Python bytecode)", "tool")
    for dirpath, dirnames, _filenames in os.walk(base):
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
