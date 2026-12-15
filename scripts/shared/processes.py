"""Process ownership, kill-on-close jobs, listener inspection and backend readiness shared by every role.

Windows Job Object: kill-on-close backstop for SPLIT_DEPENDENT/MERGE launches -
  every process assigned to it dies the instant the launching process exits,
  for ANY reason: normal exit, crash, or the terminal window being closed
  outright, where our own Python cleanup code never gets a chance to run
SPLIT_INDEPENDENT launches skip the job entirely: the process outlives the
  launcher and every other terminal by design
Assigning a process to the job is enough. The OS itself enforces the kill,
  no cooperation from us required once assigned
Child processes spawned by an assigned process (e.g. koboldcpp.exe spawned
  by the PowerShell tee wrapper) automatically join the same job

PROCESS_SET_QUOTA | PROCESS_TERMINATE
"""

import contextlib
import ctypes
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Iterable
from ctypes import wintypes
from typing import cast

import psutil

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.shared.tables import render_table
from scripts.shared.wait import http_ready

ROUTES = {
    "llamacpp": "/health",
    "audiocpp": "/health",
    "sdcpp": "/v1/models",
    "koboldcpp": "/api/v1/model",
    "strata": "/v1/models",
}


_job_handle = None

if sys.platform == "win32":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _JOB_OBJECT_EXTENDED_LIMIT_INFO = 9
    _PROCESS_JOB_ACCESS = 0x0101
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_QUERY_LIMITED = 0x1000
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ulong)]
    _kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, ctypes.c_uint]

    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    def _ensure_job() -> wintypes.HANDLE:
        global _job_handle
        if _job_handle is None:
            job = _kernel32.CreateJobObjectW(None, None)
            if not job:
                raise ctypes.WinError(ctypes.get_last_error())
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _kernel32.SetInformationJobObject(
                job, _JOB_OBJECT_EXTENDED_LIMIT_INFO, ctypes.byref(info), ctypes.sizeof(info)
            ):
                error = ctypes.WinError(ctypes.get_last_error())
                _kernel32.CloseHandle(job)
                raise error
            _job_handle = job
        return _job_handle


def assign_process_to_job(pid: int) -> None:
    """Attach pid to the launcher's kill-on-close job object.

    - No-op on non-Windows. POSIX bound launches set the equivalent at spawn instead
    - Skip exited PIDs. Surface permission and job-assignment failures.

    ERROR_INVALID_PARAMETER: PID no longer exists
    """
    if sys.platform != "win32":
        return
    handle = _kernel32.OpenProcess(_PROCESS_JOB_ACCESS, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:
            return
        raise ctypes.WinError(error)
    try:
        if not _kernel32.AssignProcessToJobObject(_ensure_job(), handle):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _kernel32.CloseHandle(handle)


def assign_current_process_to_job() -> bool:
    """Best-effort: put the test runner itself in the kill-on-close job.

    A nested/foreign job can reject this. Children are still assigned
    individually, so a failed call only loses the race-window protection.
    """
    if sys.platform != "win32":
        return False
    handle = _kernel32.OpenProcess(_PROCESS_JOB_ACCESS, False, os.getpid())
    if not handle:
        return False
    try:
        return bool(_kernel32.AssignProcessToJobObject(_ensure_job(), handle))
    except OSError:
        return False
    finally:
        _kernel32.CloseHandle(handle)


def _pid_alive(pid: int) -> bool:
    """STILL_ACTIVE."""
    if sys.platform != "win32":
        if not psutil.pid_exists(pid):
            return False
        try:
            return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False
        except psutil.Error:
            return True
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259
    finally:
        _kernel32.CloseHandle(handle)


def process_start_time(pid: int) -> float | None:
    """Wall-clock creation time of pid, or None when it is gone or unreadable."""
    try:
        return psutil.Process(pid).create_time()
    except (psutil.Error, OSError):
        return None


def descendant_pids(pid: int) -> set[int]:
    """Every current descendant of pid, sampled before the kill severs the parent links."""
    try:
        return {child.pid for child in psutil.Process(pid).children(recursive=True)}
    except (psutil.Error, OSError):
        return set()


def _listening_pids(targets: set[str]) -> list[tuple[str, str]]:
    """(port, pid) for every listener on one of `targets`, from netstat on Windows and psutil elsewhere."""
    if sys.platform != "win32":
        found = []
        for connection in psutil.net_connections(kind="inet"):
            if connection.pid is None or not connection.laddr:
                continue
            if connection.type != socket.SOCK_STREAM or connection.status != psutil.CONN_LISTEN:
                continue
            if str(connection.laddr.port) in targets:
                found.append((str(connection.laddr.port), str(connection.pid)))
        return found
    result = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, check=False)
    return [
        (line.split()[1].rsplit(":", 1)[-1], line.split()[-1])
        for line in result.stdout.splitlines()
        if "LISTENING" in line and len(line.split()) >= 5 and line.split()[1].rsplit(":", 1)[-1] in targets
    ]


def listening_process_ids(port: int) -> list[int]:
    return sorted({int(pid) for _, pid in _listening_pids({str(port)})})


def listening_pids_by_port(ports: Iterable[int]) -> dict[int, list[int]]:
    """Every listener PID by port from one snapshot, instead of one scan per port."""
    pairs = _listening_pids({str(port) for port in ports})
    return {port: sorted({int(pid) for text, pid in pairs if int(text) == port}) for port in ports}


def describe_process(pid: int) -> str:
    """Human-readable owner for a pid, used when refusing to touch a listener."""
    try:
        info = psutil.Process(int(pid)).as_dict(attrs=["name", "exe", "cmdline"], ad_value=None)
    except (psutil.Error, OSError, ValueError):
        return "unknown owner"
    name = info.get("name") or info.get("exe") or "unknown"
    cmdline = " ".join(info.get("cmdline") or [])[:200]
    return f"{name} | {info.get('exe')} | {cmdline}"


def sweep_escaped_children(ports: int | list[int], since: float | None, known: set[int] | None = None) -> list[int]:
    """Kill listeners on `ports` that started at or after `since`.

    - A descendant in its own console or session escapes a tree kill, so the
      tree kill cannot reach it. The port it holds is the only reliable handle
    - `since` is the create time of the process we just killed: anything older
      predates this run and is left alone, so a user's own server is never taken

    A descendant the tree kill could not reach in time is the normal case for a
      console wrapper. Only a pid outside the tree is an actual escape
    """
    if since is None:
        return []
    targets = [ports] if isinstance(ports, int) else list(ports)
    killed: list[int] = []
    kinds: list[str] = []
    for port in targets:
        for pid in listening_process_ids(port):
            started = process_start_time(pid)
            if started is None or started < since - 1.0:
                continue
            kill_process_tree(pid)
            killed.append(pid)
            kinds.append("stopped remaining child" if known and pid in known else "swept escaped child")
    if killed:
        print(render_table([[kind, str(pid)] for kind, pid in zip(kinds, killed, strict=True)], ("kind", "pid")))
    return killed


def _kill_tree_posix(pid: int, known: set[int]) -> None:
    """Kill a POSIX tree by process group when pid leads one, else by the sampled descendants.

    The group kill also reaches grandchildren whose intermediate parent already
    died and which a tree walk can no longer see. Absent group primitives (a
    patched platform on Windows) fall through to the per-pid kills.
    """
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


def kill_process_tree(pid: int, ports: int | list[int] | None = None) -> None:
    """Force-kill pid and its full descendant tree.

    - Used for explicit shutdown (e.g. Ctrl+C)
    - On Windows the Job Object above is the backstop for cases where this
      code never runs at all
    - taskkill reports access denied on stderr while still exiting, so the
      pid is re-read afterwards. A refused kill falls back to a direct
      TerminateProcess instead of leaving an orphan holding the port and VRAM
    - ports: also sweep these service ports for descendants that escaped the
      tree (a child in its own console or session escapes a tree kill)

    an already-dead pid is the normal case for a shutdown path, not a fault
    """
    started = process_start_time(pid)
    known = descendant_pids(pid)

    if sys.platform != "win32":
        _kill_tree_posix(pid, known)
        if ports:
            sweep_escaped_children(ports, started, known)
        if _pid_alive(pid):
            print(f"[launcher] WARN: pid {pid} survived the kill")
        return

    result = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, text=True, check=False)
    detail = f"{result.stdout or ''}{result.stderr or ''}".strip()

    if _pid_alive(pid):
        handle = _kernel32.OpenProcess(_PROCESS_TERMINATE, False, pid)
        if handle:
            try:
                _kernel32.TerminateProcess(handle, 1)
            finally:
                _kernel32.CloseHandle(handle)

    if ports:
        sweep_escaped_children(ports, started, known)

    benign = ("not found", "no running instance", "could not find")
    if _pid_alive(pid):
        print(f"[launcher] WARN: pid {pid} survived taskkill{': ' + detail.splitlines()[-1] if detail else ''}")
    elif result.returncode != 0 and not any(marker in detail.lower() for marker in benign):
        print(f"[launcher] WARN: taskkill could not kill pid {pid}: {detail.splitlines()[-1] if detail else ''}")


def kill_processes_on_ports(ports: int | list[int]) -> None:
    """a refused kill can still exit cleanly, so re-read the port before claiming it clear."""
    targets = {str(port) for port in ([ports] if isinstance(ports, int) else ports)}

    for pid in {pid for _, pid in _listening_pids(targets)}:
        if sys.platform != "win32":
            kill_process_tree(int(pid))
            continue
        _ = subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True, check=False)
        if _pid_alive(int(pid)):
            handle = _kernel32.OpenProcess(_PROCESS_TERMINATE, False, int(pid))
            if handle:
                try:
                    _kernel32.TerminateProcess(handle, 1)
                finally:
                    _kernel32.CloseHandle(handle)

    still = {port for port, _ in _listening_pids(targets)}
    for port in sorted(targets):
        if port in still:
            print(f"[launcher] WARN: port {port} still listening", flush=True)
        else:
            print(f"[launcher] cleared port {port}", flush=True)


def kill_owned_processes_on_ports(ports: int | list[int], owned_pids: set[int] | list[int]) -> None:
    """Stop listeners only when this run spawned them, and refuse unowned ones by name."""
    owned = {int(pid) for pid in owned_pids}
    targets = [ports] if isinstance(ports, int) else list(ports)
    refused: list[str] = []
    for port in targets:
        for pid in listening_process_ids(port):
            if pid in owned:
                kill_process_tree(pid, ports=port)
            else:
                refused.append(f"port {port} pid {pid} ({describe_process(pid)})")
    if refused:
        raise RuntimeError("Refusing to stop unowned listeners: " + "; ".join(refused))


def ready_url(backend: str, port: int, host: str = "127.0.0.1") -> str:
    return f"http://{host}:{port}{ROUTES[backend]}"


def backend_for_port(port: int) -> str:
    """Which backend answers on this port. KoboldCpp serves no /health, so a wrong guess reads as down."""
    if port in (base_cfg.SDCPP_SERVICE.port, base_cfg.SDCPP_SERVICE.internal_port):
        return "sdcpp"
    if port in (speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port, cast(int, speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"])):
        return "koboldcpp"
    return "llamacpp"


def backend_running(port: int, timeout: float = 2.0, *, backend: str | None = None) -> bool:
    """True if the backend's shared readiness route answers right now.

    - Generic check for any backend (llamacpp 9931, audiocpp 8889, sdcpp 1235,
      koboldcpp 5001, ports from the launcher settings)
    - Session-locality check for llamacpp: an agent that's still talking while
      this returns False is NOT being served by the local llama-server.
    """
    selected = backend or backend_for_port(port)
    return http_ready(ready_url(selected, port), timeout=timeout)


def llama_server_running(timeout: float = 2.0) -> bool:
    """backend_running(base_cfg.LLAMACPP_SERVICE.port). Kept as the named session-locality check."""
    return backend_running(base_cfg.LLAMACPP_SERVICE.port, timeout=timeout)
