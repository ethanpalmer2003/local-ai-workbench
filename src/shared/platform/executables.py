"""Executable lookup shared by the OS-specific path bindings."""

import os
import shutil
from collections.abc import Mapping
from pathlib import Path

from src.shared.platform.selection import IS_WINDOWS


def same_executable_name(first: str | Path, second: str | Path) -> bool:
    """Compare executable file names using the host's case rules."""
    left = Path(first).name
    right = Path(second).name
    return left.casefold() == right.casefold() if IS_WINDOWS else left == right


def which_executable(command: str, path: str | None = None) -> str | None:
    """Find a command on PATH and return its canonical executable name."""
    found = shutil.which(command, path=path)
    if found is None or not IS_WINDOWS:
        return found
    location = Path(found)
    canonical = location.with_name(location.name.casefold())
    return str(canonical)


def configured_or_path(env: Mapping[str, str] | None, key: str, command: str) -> Path | None:
    """An explicit environment override or an executable found on PATH."""
    values = os.environ if env is None else env
    override = values.get(key)
    if override:
        return Path(override)
    found = which_executable(command, path=values.get("PATH"))
    return Path(found) if found else None
