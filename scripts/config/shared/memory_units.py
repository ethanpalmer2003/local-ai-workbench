"""One global memory unit choice shared by every size formatter.

`MEMORY_UNIT` in the environment wins. otherwise the local overlay's ui.json chooses. The default is
GiB (binary). GB switches both the large and small steps to decimal units.
"""

import os
from enum import Enum

from scripts.config import local_overlay

DEFAULT_UNIT = "GiB"
UI_SETTING_KEY = "memory_unit"


class MemoryUnit(str, Enum):
    GIB = "GiB"
    GB = "GB"

    @property
    def divider(self) -> float:
        return 1024.0**3 if self is MemoryUnit.GIB else 1e9

    @property
    def ladder(self) -> tuple[tuple[str, float], ...]:
        if self is MemoryUnit.GB:
            return (("B", 1.0), ("KB", 1e3), ("MB", 1e6), ("GB", 1e9))
        return (("B", 1.0), ("KiB", 1024.0), ("MiB", 1024.0**2), ("GiB", 1024.0**3))


def memory_unit() -> MemoryUnit:
    """The active display unit, ignoring malformed values by falling back to GiB."""
    raw = os.environ.get("MEMORY_UNIT") or local_overlay.ui_setting(UI_SETTING_KEY, DEFAULT_UNIT)
    try:
        return MemoryUnit(raw)
    except ValueError:
        return MemoryUnit.GIB


def set_memory_unit(value: str) -> str:
    """Persist one valid unit choice globally. raises ValueError for anything else."""
    chosen = MemoryUnit(value)
    local_overlay.set_ui_setting(UI_SETTING_KEY, chosen.value)
    return chosen.value


def format_memory(value_bytes: float, *, unit: MemoryUnit | None = None, decimals: int = 1) -> str:
    """A byte count as one labeled value in the active unit."""
    chosen = memory_unit() if unit is None else unit
    scaled = value_bytes / chosen.divider
    return f"{scaled:.{decimals}f} {chosen.value}"


def human_size(value: int | float, *, unit: MemoryUnit | None = None) -> str:
    """Bytes as a short ladder string. a non-positive count is a dash."""
    amount = int(value)
    if amount <= 0:
        return "-"
    chosen = memory_unit() if unit is None else unit
    ladder = chosen.ladder
    selected = ladder[0]
    for item in ladder[1:]:
        if amount < item[1]:
            break
        selected = item
    name, divisor = selected
    if name == "B":
        return f"{amount} B"
    return f"{value / divisor:.1f} {name}"
