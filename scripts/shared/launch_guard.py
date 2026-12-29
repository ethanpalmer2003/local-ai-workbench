"""Single-instance launch ownership shared by the batch runners and launcher plumbing.

- Every launch identity records its process and any dedicated command window in one state registry
- Starting the same identity again stops the previous tree and terminal before the new launch
- Create times guard against a recycled pid being mistaken for the previous launch
"""

import json
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import psutil

from scripts.config import project_config as project_cfg
from scripts.shared.io import atomic
from scripts.shared.processes import kill_process_tree, process_start_time

REGISTRY_PATH = project_cfg.LAUNCH_OWNERS_FILE


def _load(path: Path) -> dict[str, dict[str, Any]]:
    owners: dict[str, dict[str, Any]] = {}
    for key, value in atomic.read_json_object(path).items():
        if isinstance(value, dict):
            owners[key] = value
    return owners


def _store(path: Path, owners: Mapping[str, Mapping[str, Any]]) -> None:
    atomic.write_text(path, json.dumps(owners, indent=2, sort_keys=True) + "\n")


def _alive(pid: int, created: float) -> bool:
    try:
        process = psutil.Process(int(pid))
        if process.status() == psutil.STATUS_ZOMBIE:
            return False
        current = process.create_time()
    except (psutil.Error, OSError, ValueError):
        return False
    return abs(current - created) < 0.5


def _entry_target(entry: Mapping[str, Any], key: str) -> tuple[int, float] | None:
    pid = entry.get(key)
    created = entry.get(f"{key}_created")
    if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(created, int | float):
        return None
    return pid, float(created)


def _ancestor_pids(process: psutil.Process | None = None) -> set[int]:
    """The current process and every parent above it, so a launch never kills its own chain."""
    current = psutil.Process() if process is None else process
    pids: set[int] = set()
    while current is not None:
        pids.add(int(current.pid))
        try:
            parent = current.parent()
        except (psutil.Error, OSError):
            break
        if parent is None or parent.pid == current.pid:
            break
        current = parent
    return pids


def _target_pid(entry: Mapping[str, Any], is_alive: Callable[[int, float], bool], keep: set[int]) -> int | None:
    host = _entry_target(entry, "host_pid")
    if host is not None and host[0] not in keep and is_alive(*host):
        return host[0]
    own = _entry_target(entry, "pid")
    if own is not None and own[0] not in keep and is_alive(*own):
        return own[0]
    return None


def _entry_alive(entry: Mapping[str, Any], is_alive: Callable[[int, float], bool]) -> bool:
    for key in ("host_pid", "pid"):
        target = _entry_target(entry, key)
        if target is not None and is_alive(*target):
            return True
    return False


def replace_existing(
    identity: str,
    *,
    path: Path | None = None,
    protected: Iterable[int] | None = None,
    kill: Callable[[int], object] | None = None,
    alive: Callable[[int, float], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = 5.0,
) -> int | None:
    """Stop the recorded launch for identity and return the killed pid, or None when nothing ran."""
    registry = REGISTRY_PATH if path is None else path
    owners = _load(registry)
    entry = owners.get(identity)
    if entry is None:
        return None
    keep = _ancestor_pids() if protected is None else set(protected)
    is_alive = _alive if alive is None else alive
    killer = kill_process_tree if kill is None else kill
    target = _target_pid(entry, is_alive, keep)
    if target is not None:
        killer(target)
        deadline = time.monotonic() + timeout
        while _entry_alive(entry, is_alive) and time.monotonic() < deadline:
            sleep(0.05)
    owners.pop(identity, None)
    _store(registry, owners)
    return target


def record_launch(
    identity: str,
    pid: int,
    *,
    host_pid: int | None = None,
    host_created: float | None = None,
    created: float | None = None,
    path: Path | None = None,
    start_time: Callable[[int], float | None] | None = None,
) -> None:
    """Record the process now running identity, replacing any stale entry."""
    registry = REGISTRY_PATH if path is None else path
    lookup = process_start_time if start_time is None else start_time
    stamp = lookup(pid) if created is None else created
    if stamp is None:
        return
    entry: dict[str, Any] = {"pid": int(pid), "pid_created": float(stamp)}
    if host_pid is not None and host_created is not None:
        entry["host_pid"] = int(host_pid)
        entry["host_pid_created"] = float(host_created)
    owners = _load(registry)
    owners[identity] = entry
    _store(registry, owners)


def release_launch(identity: str, pid: int, *, path: Path | None = None) -> None:
    """Drop the entry when it still points at this process, leaving a newer owner untouched."""
    registry = REGISTRY_PATH if path is None else path
    owners = _load(registry)
    entry = owners.get(identity)
    if entry is None or entry.get("pid") != pid:
        return
    owners.pop(identity, None)
    _store(registry, owners)
