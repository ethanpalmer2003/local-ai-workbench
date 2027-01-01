"""Catalog tools kept for explicit reinstall but skipped by routine updates."""

from dataclasses import dataclass
from pathlib import Path

from scripts.config.shared.yaml_records import load_records

RECORDS_PATH = Path(__file__).with_name("deactivated.yaml")
FIELDS = ("tool", "reason")


@dataclass(frozen=True)
class DeactivatedTool:
    """One catalog tool that is inactive here and the reason its routine install was dropped."""

    tool: str
    reason: str


def _entry(raw: object, index: int) -> DeactivatedTool:
    if not isinstance(raw, dict):
        raise ValueError(f"Deactivated tool {index} must be a mapping")
    missing = [field for field in FIELDS if not str(raw.get(field) or "").strip()]
    if missing:
        raise ValueError(f"Deactivated tool {index} is missing: {', '.join(missing)}")
    return DeactivatedTool(tool=str(raw["tool"]).strip(), reason=str(raw["reason"]).strip())


def records() -> dict[str, str]:
    """Map each inactive catalog tool to its reason, rejecting duplicate and empty entries."""
    found: dict[str, str] = {}
    for entry in load_records(RECORDS_PATH, "Deactivated tools", _entry):
        if entry.tool in found:
            raise ValueError(f"Deactivated tool repeats: {entry.tool}")
        found[entry.tool] = entry.reason
    return found
