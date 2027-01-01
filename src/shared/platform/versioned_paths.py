"""Discover installed version folders for platform path bindings."""

import re
from pathlib import Path

VERSION = re.compile(r"(\d+(?:\.\d+)*)$")


def newest_versioned(parent: Path, marker: str = "") -> Path | None:
    """The highest version-named child directory whose name carries the marker."""
    if not parent.is_dir():
        return None
    candidates: list[tuple[tuple[int, ...], str, Path]] = []
    for child in parent.iterdir():
        match = VERSION.search(child.name)
        if child.is_dir() and match is not None and marker in child.name:
            key = tuple(int(part) for part in match.group(1).split("."))
            candidates.append((key, child.name, child))
    return max(candidates)[2] if candidates else None
