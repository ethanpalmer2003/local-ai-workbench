"""Atomic file replacement for persisted state, configuration and generated records."""

import os
import threading
from pathlib import Path


def write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to a same-folder temporary file, then replace the target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write text atomically through the shared byte writer."""
    write_bytes(path, text.encode(encoding))
