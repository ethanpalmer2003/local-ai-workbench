"""Move a workspace path into a day folder under trash instead of deleting it."""

import json
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg

# - origin records live in one hidden folder per day, so entry listings and globs never see them
ORIGIN_DIR = ".origins"


def trash_root() -> Path:
    """The folder holding every dated trash folder. Computing it creates nothing."""
    return project_cfg.BASE_DIR / "trash"


def trash_dir(stamp: str | None = None) -> Path:
    """Today's folder under `trash_root()`. Computing it creates nothing."""
    return (trash_root() / (stamp or datetime.now().strftime("%Y-%m-%d"))).resolve()


def trash_path(name: str) -> Path:
    """A destination inside today's trash folder, created for the caller that names its own entry."""
    destination = trash_dir() / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


def origin_path(archived: Path) -> Path:
    """Where the record for one archived entry lives, beside the day folder rather than inside it."""
    return archived.parent / ORIGIN_DIR / f"{archived.name}.json"


def read_origin(archived: Path) -> dict[str, Any] | None:
    """The record written beside an archived entry, or None for one moved before records existed."""
    try:
        return json.loads(origin_path(archived).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_origin(archived: Path, source: Path, root: Path, kind: str, reason: str) -> None:
    try:
        relative = source.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        relative = str(source)
    record = {
        "source": relative,
        "kind": kind,
        "reason": reason,
        "archived_at": datetime.now().isoformat(timespec="seconds"),
    }
    target = origin_path(archived)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        # - the bytes moved. Failing after that would hide where they are
        print(f"[WARN] archived {source.name} without an origin record: {error}")


def archive_path(path: Path, root: Path, reason: str = "") -> Path | None:
    """Archive one path under `root` into today's trash folder, refusing anything outside that root.

    Returns where it put the path, for a caller that may have to move it back. None when there was
    nothing to keep, because the path was absent or empty and is gone. `reason` is the one line a
    later reader sees in `trash_inventory`, so name what replaced it rather than restating the move.
    """
    path = path.resolve()
    path.relative_to(root.resolve())
    if path == root.resolve():
        raise ValueError("Cannot archive the containing root")
    if not path.exists():
        return None
    if path.is_dir() and not any(path.iterdir()):
        # - an empty directory holds nothing worth keeping, so it is removed rather than archived
        path.rmdir()
        return None
    kind = "directory" if path.is_dir() else "file"
    trash = trash_dir()
    destination = trash_path(f"{path.name}-{time.time_ns()}")
    destination.relative_to(trash)
    shutil.move(str(path), str(destination))
    _write_origin(destination, path, root, kind, reason)
    return destination
