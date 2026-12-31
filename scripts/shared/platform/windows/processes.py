"""Windows 11 process ownership: job objects, listener discovery and forced tree kills."""

import ctypes
import os
import subprocess
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

__all__ = [
    "assign_current_process_to_job",
    "assign_process_to_job",
    "kill_process_for_port",
    "kill_process_tree",
    "listening_pids",
    "pid_alive",
]

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFO = 9
_PROCESS_JOB_ACCESS = 0x0101
_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_LIMITED = 0x1000
_job_handle = None
_DEFAULT_HANDLE = object()
_kernel32: Any = None


@dataclass(frozen=True)
class JobKernelHooks:
    """Win32 job-object calls a test can substitute for kernel32."""

    create_job: Callable[..., object] | None = None
    configure_job: Callable[..., object] | None = None
    open_process: Callable[..., object] | None = None
    assign_job: Callable[..., object] | None = None
    close_handle: Callable[..., object] | None = None


if ctypes is not None and hasattr(ctypes, "WinDLL"):
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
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


def _ensure_job(*, hooks: JobKernelHooks | None = None, handle: object = _DEFAULT_HANDLE):
    global _job_handle
    selected = JobKernelHooks() if hooks is None else hooks
    k: Any = _kernel32
    create_job = k.CreateJobObjectW if selected.create_job is None else selected.create_job
    configure_job = k.SetInformationJobObject if selected.configure_job is None else selected.configure_job
    close_handle = k.CloseHandle if selected.close_handle is None else selected.close_handle
    current = _job_handle if handle is _DEFAULT_HANDLE else handle
    if current is None:
        job = create_job(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not configure_job(job, _JOB_OBJECT_EXTENDED_LIMIT_INFO, ctypes.byref(info), ctypes.sizeof(info)):
            error = ctypes.WinError(ctypes.get_last_error())
            close_handle(job)
            raise error
        _job_handle = job
        return job
    return current


def assign_process_to_job(
    pid: int, *, hooks: JobKernelHooks | None = None, ensure_job: Callable[[], object] | None = None
) -> None:
    """Attach pid to the launcher's kill-on-close job object."""
    selected = JobKernelHooks() if hooks is None else hooks
    k: Any = _kernel32
    open_process = k.OpenProcess if selected.open_process is None else selected.open_process
    assign_job = k.AssignProcessToJobObject if selected.assign_job is None else selected.assign_job
    close_handle = k.CloseHandle if selected.close_handle is None else selected.close_handle
    handle = open_process(_PROCESS_JOB_ACCESS, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:
            return
        raise ctypes.WinError(error)
    try:
        job = ensure_job() if ensure_job is not None else _ensure_job(hooks=selected)
        if not assign_job(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        close_handle(handle)


def assign_current_process_to_job() -> bool:
    """Best-effort: put the test runner itself in the kill-on-close job."""
    handle = _kernel32.OpenProcess(_PROCESS_JOB_ACCESS, False, os.getpid())
    if not handle:
        return False
    try:
        return bool(_kernel32.AssignProcessToJobObject(_ensure_job(), handle))
    except OSError:
        return False
    finally:
        _kernel32.CloseHandle(handle)


def pid_alive(pid: int) -> bool:
    """True while pid still has a running Windows process handle."""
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


def listening_pids(targets: set[str]) -> list[tuple[str, str]]:
    """(port, pid) for every listener on one of targets, read from netstat."""
    result = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, check=False)
    return [
        (line.split()[1].rsplit(":", 1)[-1], line.split()[-1])
        for line in result.stdout.splitlines()
        if "LISTENING" in line and len(line.split()) >= 5 and line.split()[1].rsplit(":", 1)[-1] in targets
    ]


def _terminate_process(pid: int) -> None:
    handle = _kernel32.OpenProcess(_PROCESS_TERMINATE, False, pid)
    if handle:
        try:
            _kernel32.TerminateProcess(handle, 1)
        finally:
            _kernel32.CloseHandle(handle)


def kill_process_tree(
    pid: int,
    known: set[int],
    sweep: Callable[[], None],
    alive: Callable[[int], bool],
    *,
    run: Callable[..., Any] | None = None,
) -> None:
    """Force-kill pid and its full Windows process tree, with a handle fallback."""
    del known
    runner = subprocess.run if run is None else run
    result = runner(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, text=True, check=False)
    detail = f"{result.stdout or ''}{result.stderr or ''}".strip()
    if alive(pid):
        _terminate_process(pid)
    sweep()
    benign = ("not found", "no running instance", "could not find")
    if alive(pid):
        print(f"[launcher] WARN: pid {pid} survived taskkill{': ' + detail.splitlines()[-1] if detail else ''}")
    elif result.returncode != 0 and not any(marker in detail.lower() for marker in benign):
        print(f"[launcher] WARN: taskkill could not kill pid {pid}: {detail.splitlines()[-1] if detail else ''}")


def kill_process_for_port(pid: int, _kill_tree: Callable[[int], None], alive: Callable[[int], bool]) -> None:
    """Stop one port listener on Windows using taskkill's single-pid form."""
    _ = subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, check=False)
    if alive(pid):
        _terminate_process(pid)


def _allow_reuse_address() -> bool:
    """Windows refuses to share a bound port, so SO_REUSEADDR stays off."""
    return False
