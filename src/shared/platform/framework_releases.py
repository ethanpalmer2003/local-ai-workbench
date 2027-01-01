"""GitHub release filename patterns for every framework, one table for both operating systems."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

TABLE_PATH = Path(__file__).with_name("framework_releases.yaml")


@lru_cache(maxsize=1)
def table() -> dict[str, Any]:
    """The parsed release filename pattern table."""
    payload = yaml.safe_load(TABLE_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Framework release pattern table must be a mapping")
    return payload


def assets(section: str, target: str) -> dict[str, str]:
    """Release filename patterns for one download spec section and target operating system."""
    records = table().get(section.lower())
    if not isinstance(records, dict):
        raise KeyError(f"Unknown framework release section: {section}")
    selected: dict[str, str] = {}
    for key, variants in records.items():
        if not isinstance(variants, dict):
            raise ValueError(f"Framework release entry {section}.{key} must be a mapping")
        pattern = variants.get(target)
        if isinstance(pattern, str) and pattern:
            selected[str(key)] = pattern
    if not selected:
        raise KeyError(f"No framework release patterns for {section} on {target}")
    return selected
