"""Data volume mount status and mount action."""

from pathlib import Path
from typing import TypedDict

from src.config import project_config as project_cfg
from src.shared.platform import api as platform_api


class DataMountRow(TypedDict):
    """Mount state for the data folder shown in the workbench header."""

    mounted: bool
    mountable: bool
    path: str


def _target(target: Path | None) -> Path:
    return project_cfg.DATA_DIR if target is None else target


def status_row(target: Path | None = None) -> DataMountRow:
    """Report whether the data folder is mounted and whether its volume can be mounted."""
    data_dir = _target(target)
    resolved = data_dir.resolve()
    device = platform_api.autostart_data_volume_device(resolved)
    return {"mounted": data_dir.is_dir(), "mountable": device is not None, "path": resolved.as_posix()}


def mount(target: Path | None = None) -> DataMountRow:
    """Mount the data volume when needed, then return the current status."""
    data_dir = _target(target)
    row = status_row(data_dir)
    if row["mounted"]:
        return row
    if not platform_api.autostart_mount_data(data_dir):
        raise RuntimeError(f"Could not mount data volume at {row['path']}")
    return status_row(data_dir)
