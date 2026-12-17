"""Move a workspace path into a day folder under trash instead of deleting it.

origin records live in one hidden folder per day, so
entry listings and globs never see them
"""

import json
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic

ORIGIN_DIR = ".origins"


def trash_root(base_dir: Path | None = None) -> Path:
    """The folder holding every dated trash folder. Computing it creates nothing."""
    return (project_cfg.BASE_DIR if base_dir is None else base_dir) / "trash"


def trash_dir(stamp: str | None = None, base_dir: Path | None = None) -> Path:
    """Today's folder under `trash_root()`. Computing it creates nothing."""
    return (trash_root(base_dir) / (stamp or datetime.now().strftime("%Y-%m-%d"))).resolve()


def _trash_path(name: str, base_dir: Path | None = None) -> Path:
    """A destination inside today's trash folder, created for the caller that names its own entry."""
    destination = trash_dir(base_dir=base_dir) / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


def _origin_path(archived: Path) -> Path:
    """Where the record for one archived entry lives, beside the day folder rather than inside it."""
    return archived.parent / ORIGIN_DIR / f"{archived.name}.json"


def read_origin(archived: Path) -> dict[str, Any] | None:
    """The record written beside an archived entry, or None for one moved before records existed."""
    try:
        return json.loads(_origin_path(archived).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_origin(
    archived: Path, source: Path, root: Path, kind: str, reason: str, base_dir: Path | None = None
) -> None:
    """the bytes moved. Failing after that would hide where they are."""
    try:
        relative = source.relative_to(project_cfg.BASE_DIR if base_dir is None else base_dir).as_posix()
    except ValueError:
        relative = str(source)
    record = {
        "source": relative,
        "kind": kind,
        "reason": reason,
        "archived_at": datetime.now().isoformat(timespec="seconds"),
    }
    target = _origin_path(archived)
    try:
        atomic.write_text(target, json.dumps(record, indent=2) + "\n")
    except OSError as error:
        print(f"[WARN] archived {source.name} without an origin record: {error}")


def archive_path(path: Path, root: Path, reason: str = "", *, base_dir: Path | None = None) -> Path | None:
    """Archive one path under `root` into today's trash folder, refusing anything outside that root.

    Returns where it put the path, for a caller that may have to move it back. None when there was
    nothing to keep, because the path was absent or empty and is gone. `reason` is the one line a
    later reader sees in `trash_inventory`, so name what replaced it rather than restating the move.
    an empty directory holds nothing worth keeping, so it is removed rather than archived
    """
    path = path.resolve()
    path.relative_to(root.resolve())
    if path == root.resolve():
        raise ValueError("Cannot archive the containing root")
    if not path.exists():
        return None
    if path.is_dir() and not any(path.iterdir()):
        path.rmdir()
        return None
    kind = "directory" if path.is_dir() else "file"
    trash = trash_dir(base_dir=base_dir)
    destination = _trash_path(f"{path.name}-{time.time_ns()}", base_dir=base_dir)
    destination.relative_to(trash)
    shutil.move(str(path), str(destination))
    _write_origin(destination, path, root, kind, reason, base_dir)
    return destination
