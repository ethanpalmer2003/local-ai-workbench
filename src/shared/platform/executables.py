"""Executable lookup shared by the OS-specific path bindings."""

import os
import shutil
from collections.abc import Mapping
from pathlib import Path


def configured_or_path(env: Mapping[str, str] | None, key: str, command: str) -> Path | None:
    """An explicit environment override or an executable found on PATH."""
    values = os.environ if env is None else env
    override = values.get(key)
    if override:
        return Path(override)
    found = shutil.which(command, path=values.get("PATH"))
    return Path(found) if found else None
