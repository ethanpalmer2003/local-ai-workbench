"""Validated JSON values: parsed payloads stay unknown until their container type is checked."""

from typing import Any


def _typed_value[T](value: object, expected: type[T], label: str, where: str) -> T:
    """The payload as one JSON container, or ValueError naming where the shape was wrong."""
    if not isinstance(value, expected):
        raise ValueError(f"{where}: expected a JSON {label}, got {type(value).__name__}")
    return value


def number_value(value: object) -> float | None:
    """A JSON number as a float, or None for booleans and non-numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def object_value(value: object, where: str = "JSON payload") -> dict[str, Any]:
    """The payload as a JSON object, or ValueError naming where the shape was wrong."""
    return _typed_value(value, dict, "object", where)


def list_value(value: object, where: str = "JSON payload") -> list[Any]:
    """The payload as a JSON array, or ValueError naming where the shape was wrong."""
    return _typed_value(value, list, "array", where)
