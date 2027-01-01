"""Shared Workbench response cache with short volatile lifetimes."""

import time
from collections.abc import Callable
from typing import Any

_cache: dict[str, tuple[float, Any]] = {}


def cached[T](key: str, ttl: float, produce: Callable[[], T]) -> T:
    """A generous server-side cache: repeat page loads coalesce instead of re-probing.

    Static facts (catalog installs, run folders, log listings) keep long lives. Volatile service
    state keeps a few seconds, which is long enough to coalesce a burst of page loads and short
    enough to stay truthful. Actions invalidate the volatile keys (see invalidate_caches).
    """
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < ttl:
        return hit[1]
    value = produce()
    _cache[key] = (now, value)
    return value


def invalidate_caches() -> None:
    """Drop volatile service state after a workbench action changed it. Static facts stay cached."""
    for key in ("services", "status", "memory-consumers"):
        _cache.pop(key, None)
