"""Atomic file replacement for persisted state, configuration and generated records."""

import os
import threading
import time
from pathlib import Path

REPLACE_ATTEMPTS = 4
REPLACE_BACKOFF_S = 0.05


def _replace(temporary: Path, target: Path) -> None:
    """Replace the target, retrying a transient Windows sharing violation."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            os.replace(temporary, target)
            return
        except PermissionError:
            if attempt + 1 == REPLACE_ATTEMPTS:
                raise
            time.sleep(REPLACE_BACKOFF_S * (attempt + 1))


def write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to a same-folder temporary file, then replace the target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_bytes(data)
        _replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write text atomically through the shared byte writer."""
    write_bytes(path, text.encode(encoding))
