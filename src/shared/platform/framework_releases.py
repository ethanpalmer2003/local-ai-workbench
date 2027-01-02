"""GitHub release filename patterns by framework family, then operating system, then artifact key."""

import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from src.shared.platform import api as platform_api

TABLE_PATH = Path(__file__).with_name("framework_releases.yaml")
FALLBACK_UBUNTU_VERSION = "24.04"
UBUNTU_VERSION_PLACEHOLDER = "{ubuntu_version}"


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
    variants = records.get(target)
    if not isinstance(variants, dict):
        raise KeyError(f"No framework release patterns for {section} on {target}")
    selected: dict[str, str] = {}
    for key, pattern in variants.items():
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"Framework release entry {section}.{target}.{key} must be a non-empty string")
        selected[str(key)] = pattern
    if not selected:
        raise KeyError(f"No framework release patterns for {section} on {target}")
    return selected


def ubuntu_asset_versions() -> tuple[str, ...]:
    """Ubuntu release versions to try, newest supported host release first then 24.04."""
    current = platform_api.ubuntu_release_version()
    ordered = [current] if current else []
    if FALLBACK_UBUNTU_VERSION not in ordered:
        ordered.append(FALLBACK_UBUNTU_VERSION)
    return tuple(ordered)


def expand_ubuntu_pattern(pattern: str, versions: Sequence[str] | None = None) -> tuple[str, ...]:
    """Expand a versioned Ubuntu release pattern in preference order."""
    if UBUNTU_VERSION_PLACEHOLDER not in pattern:
        return (pattern,)
    selected = ubuntu_asset_versions() if versions is None else tuple(versions)
    if not selected:
        selected = (FALLBACK_UBUNTU_VERSION,)
    return tuple(pattern.replace(UBUNTU_VERSION_PLACEHOLDER, re.escape(version)) for version in selected)
