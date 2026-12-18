"""Shared file-size measurement and one human-readable size format."""

import os
from pathlib import Path


def tree_usage(root: Path) -> tuple[int, int]:
    """Count files and bytes under one tree, from one scandir pass that follows no links."""
    files, size, _owned, _mine, _others = classified_usage(root, set(), set())
    return files, size


def owned_usage(root: Path, owned: set[Path]) -> tuple[int, int, int]:
    """Backward-compatible wrapper returning files, bytes and owned files only."""
    files, size, owned_files, _mine, _others = classified_usage(root, owned, set())
    return files, size, owned_files


def classified_usage(
    root: Path, owned: set[Path], mine_generated_roots: set[Path], *, base_dir: Path | None = None
) -> tuple[int, int, int, int, int]:
    """Count files, bytes and the three file kinds under one tree, from one scandir pass."""
    base = root if base_dir is None else base_dir
    relative_mine = {
        path.relative_to(base).as_posix() if path.is_relative_to(base) else path.as_posix()
        for path in mine_generated_roots
    }
    files = 0
    size = 0
    owned_files = 0
    mine_files = 0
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
                    path = Path(entry.path)
                    if path in owned:
                        owned_files += 1
                    elif _is_mine_generated(path, base, relative_mine):
                        mine_files += 1
            except OSError:
                continue
    others_files = files - owned_files - mine_files
    return files, size, owned_files, mine_files, others_files


def _is_mine_generated(path: Path, base: Path, relative_roots: set[str]) -> bool:
    """Whether an untracked file sits under a root this workspace writes."""
    try:
        relative = path.relative_to(base).as_posix()
    except ValueError:
        return False
    return any(relative == item or relative.startswith(item.rstrip("/") + "/") for item in relative_roots)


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
