"""Shared file-size measurement and one human-readable size format."""

import os
from pathlib import Path


def tree_usage(root: Path) -> tuple[int, int]:
    """Count files and bytes under one tree, from one scandir pass that follows no links."""
    files = 0
    size = 0
    pending = [root]
    while pending:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    files += 1
                    size += entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return files, size


def human_size(value: int) -> str:
    """Bytes as a short unit string, with a dash for nothing measured."""
    if value <= 0:
        return "-"
    scaled = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if scaled < 1024 or unit == "GiB":
            return f"{scaled:.1f} {unit}" if unit != "B" else f"{value} B"
        scaled /= 1024.0
    return f"{scaled:.1f} GiB"
