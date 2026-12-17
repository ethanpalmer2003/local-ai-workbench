"""Shared cleanup and ownership primitives. Callers retain ownership/reuse policy.

Reuse these primitives. Reuse/isolation policy belongs to the calling adapter.
Readiness lives in scripts.shared.wait, where every role can reach it.
"""

import subprocess
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import psutil

from scripts.launchers import launch_util


def owned_module_worker(process, module: str, *, process_factory: Callable[[int], Any] | None = None):
    """Resolve a Python redirector's real worker only within its owned descendants.

    a worker that exited between the tree walk and
    the read is not a candidate
    """

    construct = psutil.Process if process_factory is None else process_factory
    root = construct(process.pid)
    matches = []
    for candidate in (root, *root.children(recursive=True)):
        try:
            args = candidate.cmdline()
            parent = candidate.ppid()
        except psutil.Error:
            continue
        if "-m" in args and args[args.index("-m") + 1 : args.index("-m") + 2] == [module]:
            matches.append((candidate.pid, parent))
    parents = {parent for _pid, parent in matches}
    leaves = [pid for pid, _parent in matches if pid not in parents]
    if len(leaves) != 1:
        raise RuntimeError(f"Cannot identify one owned module worker for {module}")
    return SimpleNamespace(pid=leaves[0], poll=process.poll)


def stop_owned(
    process: subprocess.Popen[Any],
    title: str = "service",
    timeout: float = 15,
    graceful: bool = False,
    kill_timeout: float = 5,
    *,
    kill: Callable[[int], None] | None = None,
) -> None:
    """Only call with a process started/owned by the current operation. The exit status is printed."""
    launch_util.stop_process(process, title, timeout=timeout, graceful=graceful, kill_timeout=kill_timeout, kill=kill)
