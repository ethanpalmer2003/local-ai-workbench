"""Linux process ownership: process groups, psutil listener discovery and tree kills."""

import contextlib
import os
import signal
import socket
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

psutil = None


@dataclass(frozen=True)
class PosixOps:
    getpgid: Callable[[int], int] | None = None
    killpg: Callable[[int, int], None] | None = None
    kill: Callable[[int, int], None] | None = None


__all__ = [
    "assign_current_process_to_job",
    "assign_process_to_job",
    "kill_process_for_port",
    "kill_process_tree",
    "listening_pids",
    "pid_alive",
]


def assign_process_to_job(pid: int) -> None:
    """No-op: Linux binds launches at spawn through the parent-death signal."""
    del pid


def assign_current_process_to_job() -> bool:
    """Linux has no job object to attach the runner to."""
    return False


def _psutil():
    """Load psutil on first use, after the target package import is complete."""
    global psutil
    if psutil is None:
        import psutil as module

        psutil = module
    return psutil


def pid_alive(pid: int) -> bool:
    """True unless psutil reports the pid missing or a zombie."""
    process_lib = _psutil()
    if not process_lib.pid_exists(pid):
        return False
    try:
        return process_lib.Process(pid).status() != process_lib.STATUS_ZOMBIE
    except process_lib.NoSuchProcess:
        return False
    except process_lib.Error:
        return True


def listening_pids(targets: set[str], *, process_lib: Any | None = None) -> list[tuple[str, str]]:
    """(port, pid) for every listener on one of targets, read from psutil."""
    library = _psutil() if process_lib is None else process_lib

    found = []
    for connection in library.net_connections(kind="inet"):
        if connection.pid is None or not connection.laddr:
            continue
        if connection.type != socket.SOCK_STREAM or connection.status != library.CONN_LISTEN:
            continue
        if str(connection.laddr.port) in targets:
            found.append((str(connection.laddr.port), str(connection.pid)))
    return found


def _kill_tree_posix(pid: int, known: set[int], *, ops: PosixOps | None = None) -> None:
    """Kill a POSIX tree by process group when pid leads one, else by the sampled descendants."""
    selected = PosixOps() if ops is None else ops
    sigkill = getattr(signal, "SIGKILL", 9)
    killpg = getattr(os, "killpg", None) if selected.killpg is None else selected.killpg
    getpgid = getattr(os, "getpgid", None) if selected.getpgid is None else selected.getpgid
    kill = os.kill if selected.kill is None else selected.kill
    if killpg is not None and getpgid is not None:
        try:
            if getpgid(pid) == pid:
                killpg(pid, sigkill)
                return
        except OSError:
            pass
    for child_pid in sorted(known, reverse=True):
        with contextlib.suppress(OSError):
            kill(child_pid, sigkill)
    with contextlib.suppress(OSError):
        kill(pid, sigkill)


def kill_process_tree(
    pid: int,
    descendants: set[int],
    sweep: Callable[[], None],
    alive: Callable[[int], bool],
    *,
    ops: PosixOps | None = None,
) -> None:
    """Terminate a Linux process group or the sampled descendant tree."""
    _kill_tree_posix(pid, descendants, ops=ops)
    sweep()
    if alive(pid):
        print(f"[launcher] WARN: pid {pid} survived the kill")


def kill_process_for_port(pid: int, kill_tree: Callable[[int], None], _alive: Callable[[int], bool]) -> None:
    """Stop one port listener with the shared tree kill."""
    kill_tree(pid)


def _allow_reuse_address() -> bool:
    """POSIX needs SO_REUSEADDR to rebind a listener through TIME_WAIT."""
    return True
