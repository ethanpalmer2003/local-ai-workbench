"""Linux process ownership: process groups, psutil listener discovery and tree kills."""

import contextlib
import os
import signal
import socket
from collections.abc import Callable

psutil = None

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


def listening_pids(targets: set[str]) -> list[tuple[str, str]]:
    """(port, pid) for every listener on one of targets, read from psutil."""
    process_lib = _psutil()

    found = []
    for connection in process_lib.net_connections(kind="inet"):
        if connection.pid is None or not connection.laddr:
            continue
        if connection.type != socket.SOCK_STREAM or connection.status != process_lib.CONN_LISTEN:
            continue
        if str(connection.laddr.port) in targets:
            found.append((str(connection.laddr.port), str(connection.pid)))
    return found


def _kill_tree_posix(pid: int, known: set[int]) -> None:
    """Kill a POSIX tree by process group when pid leads one, else by the sampled descendants."""
    sigkill = getattr(signal, "SIGKILL", 9)
    killpg = getattr(os, "killpg", None)
    getpgid = getattr(os, "getpgid", None)
    if killpg is not None and getpgid is not None:
        try:
            if getpgid(pid) == pid:
                killpg(pid, sigkill)
                return
        except OSError:
            pass
    for child_pid in sorted(known, reverse=True):
        with contextlib.suppress(OSError):
            os.kill(child_pid, sigkill)
    with contextlib.suppress(OSError):
        os.kill(pid, sigkill)


def kill_process_tree(pid: int, descendants: set[int], sweep: Callable[[], None], alive: Callable[[int], bool]) -> None:
    """Terminate a Linux process group or the sampled descendant tree."""
    _kill_tree_posix(pid, descendants)
    sweep()
    if alive(pid):
        print(f"[launcher] WARN: pid {pid} survived the kill")


def kill_process_for_port(pid: int, kill_tree: Callable[[int], None], _alive: Callable[[int], bool]) -> None:
    """Stop one port listener with the shared tree kill."""
    kill_tree(pid)
