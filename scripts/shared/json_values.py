"""Validated JSON values: parsed payloads stay unknown until their container type is checked."""

from typing import Any


def object_value(value: object, where: str = "JSON payload") -> dict[str, Any]:
    """The payload as a JSON object, or ValueError naming where the shape was wrong."""
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected a JSON object, got {type(value).__name__}")
    return value


def list_value(value: object, where: str = "JSON payload") -> list[Any]:
    """The payload as a JSON array, or ValueError naming where the shape was wrong."""
    if not isinstance(value, list):
        raise ValueError(f"{where}: expected a JSON array, got {type(value).__name__}")
    return value
