"""Atomic file replacement for persisted state, configuration and generated records."""

import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

REPLACE_ATTEMPTS = 4
REPLACE_BACKOFF_S = 0.05
ReplaceFn = Callable[[Path, Path], None]
SleepFn = Callable[[float], None]


def _replace(temporary: Path, target: Path, *, replace: ReplaceFn | None = None, sleep: SleepFn | None = None) -> None:
    """Replace the target, retrying a transient Windows sharing violation."""
    swap = os.replace if replace is None else replace
    pause = time.sleep if sleep is None else sleep
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            swap(temporary, target)
            return
        except PermissionError:
            if attempt + 1 == REPLACE_ATTEMPTS:
                raise
            pause(REPLACE_BACKOFF_S * (attempt + 1))


def read_json_object(path: Path) -> dict[str, object]:
    """Read one JSON object from path, returning an empty object when absent or malformed."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(key): value for key, value in payload.items()}


def write_bytes(path: Path, data: bytes, *, replace: ReplaceFn | None = None, sleep: SleepFn | None = None) -> None:
    """Write bytes to a same-folder temporary file, then replace the target."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_bytes(data)
        _replace(temporary, target, replace=replace, sleep=sleep)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_text(
    path: Path, text: str, encoding: str = "utf-8", *, replace: ReplaceFn | None = None, sleep: SleepFn | None = None
) -> None:
    """Write text atomically through the shared byte writer."""
    write_bytes(path, text.encode(encoding), replace=replace, sleep=sleep)
