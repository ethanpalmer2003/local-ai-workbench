"""Workbench single-instance takeover: a new launch stops the previous workbench first."""

import time
from collections.abc import Callable, Sequence
from typing import Protocol

import psutil

from scripts.launchers import launch_util


class _Process(Protocol):
    @property
    def pid(self) -> int: ...

    def cmdline(self) -> Sequence[str]: ...

    def parent(self) -> "_Process | None": ...


def _listeners(port: int) -> list[int]:
    return launch_util.listening_pids_by_port({port}).get(port, [])


def _is_workbench(process: _Process) -> bool:
    try:
        cmdline = " ".join(process.cmdline() or [])
    except (psutil.Error, OSError):
        return False
    return "scripts.launchers.workbench" in cmdline


def _launcher_parent(process: _Process) -> int | None:
    parent = process.parent()
    while parent is not None:
        try:
            cmdline = " ".join(parent.cmdline() or [])
        except (psutil.Error, OSError):
            cmdline = ""
        if "launch_workbench.bat" in cmdline:
            return int(parent.pid)
        parent = parent.parent()
    return None


def _ancestor_pids(process: _Process | None = None) -> set[int]:
    current = psutil.Process() if process is None else process
    pids: set[int] = set()
    while current is not None:
        pids.add(int(current.pid))
        parent = current.parent()
        if parent is None or parent.pid == current.pid:
            break
        current = parent
    return pids


def prune_stale_launchers(
    *,
    processes: Sequence[_Process] | None = None,
    protected: set[int] | None = None,
    kill: Callable[[int], object] | None = None,
) -> list[int]:
    """Close every workbench launcher window except the current process's own chain."""
    candidates = psutil.process_iter() if processes is None else processes
    keep = _ancestor_pids() if protected is None else protected
    killer = launch_util.kill_process_tree if kill is None else kill
    killed: list[int] = []
    for process in candidates:
        try:
            cmdline = " ".join(process.cmdline() or [])
        except (psutil.Error, OSError):
            continue
        pid = int(process.pid)
        if "launch_workbench.bat" not in cmdline or pid in keep:
            continue
        killer(pid)
        killed.append(pid)
    return killed


def replace_existing(
    port: int,
    *,
    listener_pids: Callable[[int], Sequence[int]] | None = None,
    process_factory: Callable[[int], _Process] | None = None,
    kill: Callable[[int], object] | None = None,
    listening: Callable[[int], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    timeout: float = 5.0,
) -> bool:
    """Stop a previous workbench on *port* and its launcher window. False when none is listening."""
    listeners = _listeners if listener_pids is None else listener_pids
    factory = psutil.Process if process_factory is None else process_factory
    killer = launch_util.kill_process_tree if kill is None else kill
    is_listening = launch_util.port_listening if listening is None else listening
    pids = list(listeners(port))
    if not pids:
        return False
    targets: set[int] = set()
    for pid in pids:
        try:
            process = factory(pid)
        except (psutil.Error, OSError) as error:
            raise RuntimeError(f"Port {port} is held by unreadable process {pid}") from error
        if not _is_workbench(process):
            raise RuntimeError(f"Port {port} is held by {launch_util.describe_process(pid)}")
        targets.add(_launcher_parent(process) or int(pid))
    for target in sorted(targets):
        killer(target)
    deadline = time.monotonic() + timeout
    while is_listening(port):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Previous workbench on port {port} did not stop")
        sleep(0.05)
    return True
