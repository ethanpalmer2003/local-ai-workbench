"""One loader for YAML record lists that configuration modules validate."""

from collections.abc import Callable
from pathlib import Path

import yaml


def load_records[T](path: Path, label: str, entry: Callable[[object, int], T]) -> list[T]:
    """Parse a YAML list and validate each entry with its owner parser."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be a list")
    return [entry(item, index) for index, item in enumerate(raw, start=1)]
