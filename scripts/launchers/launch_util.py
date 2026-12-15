"""Shared launcher plumbing.

- Shared launcher plumbing: process spawning, kill-on-close ownership,
  GPU telemetry triggers, and CLI arg building.

POSIX kill-on-close for bound launches: PR_SET_PDEATHSIG makes the kernel kill the child when
  its parent exits. The handle loads at import so the preexec callable stays a bare syscall

Windows status codes a server actually returns. Anything else prints as its hex value.
"""

import contextlib
import ctypes
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from enum import Enum
from typing import Any, TextIO

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers.runtime.gpu_memory import get_gpu_memory_snapshot, report_vram_usage_async
from scripts.shared.processes import assign_current_process_to_job as assign_current_process_to_job
from scripts.shared.processes import assign_process_to_job as assign_process_to_job
from scripts.shared.processes import backend_for_port as backend_for_port
from scripts.shared.processes import backend_running as backend_running
from scripts.shared.processes import descendant_pids as descendant_pids
from scripts.shared.processes import describe_process as describe_process
from scripts.shared.processes import kill_owned_processes_on_ports as kill_owned_processes_on_ports
from scripts.shared.processes import kill_process_tree as kill_process_tree
from scripts.shared.processes import kill_processes_on_ports as kill_processes_on_ports
from scripts.shared.processes import listening_pids_by_port as listening_pids_by_port
from scripts.shared.processes import listening_process_ids as listening_process_ids
from scripts.shared.processes import llama_server_running as llama_server_running
from scripts.shared.processes import process_start_time as process_start_time
from scripts.shared.processes import ready_url as ready_url
from scripts.shared.processes import sweep_escaped_children as sweep_escaped_children
from scripts.shared.wait import backend_unavailable, http_ready, wait_ready

_libc = ctypes.CDLL("libc.so.6", use_errno=True) if sys.platform != "win32" else None


def _set_parent_death_signal() -> None:
    """Run in the forked child before exec. Syscall only, because other threads may hold locks.

    PR_SET_PDEATHSIG
    """
    if _libc is None:
        return
    _libc.prctl(1, signal.SIGKILL)
    if os.getppid() == 1:
        os._exit(1)


def set_console_title(title: str) -> None:
    """Keep a shared-console title stable when child servers change it."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetConsoleTitleW(title)


def port_listening(port: int) -> bool:
    with socket.socket() as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def prepare_service_port(port: int, title: str) -> None:
    """Apply the configured policy to an occupied port before service startup."""
    if not port_listening(port):
        return
    policy = base_cfg.LAUNCH.existing_service_policy
    if policy != base_cfg.ExistingServicePolicy.KILL:
        raise RuntimeError(f"Service port {port} is occupied; existing-service policy is {policy.value}")
    print(f"[INFO] Stopping existing service on port {port} before starting {title}")
    kill_processes_on_ports(port)
    if port_listening(port):
        raise RuntimeError(f"Could not clear service port {port}; cannot start {title}")


def wait_for_backend(
    port: int, timeout_s: float, interval_s: float = 1.0, process: subprocess.Popen[Any] | None = None
) -> bool:
    """Bool form of wait_ready: the yes/no an adapter asks about a backend. A dead process ends the wait at once."""
    try:
        wait_ready(
            lambda: backend_running(port),
            max(timeout_s, 0),
            label=f"{backend_for_port(port)} on port {port}",
            interval=interval_s,
            process=process,
        )
        return True
    except (TimeoutError, RuntimeError):
        return False


EXIT_HINTS = {
    0xC0000005: "access violation",
    0xC000001D: "illegal instruction",
    0xC0000094: "integer divide by zero",
    0xC00000FD: "stack overflow",
    0xC000013A: "console interrupt",
    0xC0000374: "heap corruption",
    0xC0000409: "stack buffer overrun",
    0xC0000142: "DLL initialization failed",
}


def describe_exit(code: int | None) -> str:
    """A process exit as a reader can act on: `0`, `1`, or the hex status plus its name.

    Windows hands Python the unsigned status for a crash (3221225477), and other call sites pass the
    signed form, so both are normalized before the hint lookup.

    a stub process in a test reports a mock here. A diagnostic never raises on that
    """
    if code is None:
        return "still running"
    if not isinstance(code, int):
        return "unknown"
    if 0 <= code < 0x80000000:
        return str(code)
    value = code & 0xFFFFFFFF
    hint = EXIT_HINTS.get(value)
    return f"0x{value:08X} ({value}, {hint})" if hint else f"0x{value:08X} ({value})"


def _exit_line(process: subprocess.Popen[Any], title: str, state: str) -> int | None:
    code = process.poll()
    print(f"[EXIT] {title} pid {process.pid} {state}: {describe_exit(code)}", flush=True)
    return code


def report_exit(process: subprocess.Popen[Any], title: str) -> int | None:
    """Report a process that ended by itself, so its status is not mistaken for our own stop."""
    state = "already exited" if process.poll() is not None else "still running"
    return _exit_line(process, title, state)


def stop_process(
    process: subprocess.Popen[Any], title: str, *, timeout: float = 15, graceful: bool = False, kill_timeout: float = 5
) -> int | None:
    """Stop an owned process and say how it ended, separating our kill from its own death.

    The two cases carry different meaning: a status after our kill is the kill's, while a process that
    was already gone carries whatever fault ended it.

    wait() reaps the handle even when the status is already known
    """
    if process.poll() is not None:
        process.wait(timeout=timeout)
        return _exit_line(process, title, "already exited")
    if graceful:
        process.terminate()
    else:
        kill_process_tree(process.pid)
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_process_tree(process.pid)
        process.wait(timeout=kill_timeout)
    return _exit_line(process, title, "stopped by this run")


def build_cli_args(options: Mapping[str, object]) -> list[str]:
    """Convert {"m": "foo", "steps": 25, "flag": True} into ["-m", "foo", "--steps", "25", "--flag"].

    - Single-char keys get "-", longer keys get "--"
    - Keys that already start with "-" (e.g. "-ngl", "--flash-attn") are used
      as-is, unprefixed
    - None values are skipped.
    """
    args: list[str] = []
    for key, value in options.items():
        if value is None or value == "":
            continue
        flag = key if key.startswith("-") else ("-" if len(key) == 1 else "--") + key
        if isinstance(value, bool):
            if value:
                args.append(flag)
        else:
            args.append(flag)
            args.append(str(value))
    return args


def prune_stale_temp(max_age_hours: float = 24) -> int:
    """Remove PyInstaller extractions a killed child left behind in the shared temp dir.

    One-file executables extract to `_MEI*` under TEMP and only remove it on a clean exit, so a taskkill
    leaves the whole tree behind. This is the launch-time safety gate, and its age floor is what keeps a
    running child safe. Keeping the newest few by count is
    [state_cleanup.prune_extractions](../tools/state_cleanup.py), which the gate runs.
    """
    root = base_cfg.LAUNCH.temp_dir
    if not root.is_dir():
        return 0
    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for path in root.glob("_MEI*"):
        try:
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed


def _launch_mode(mode: base_cfg.ConsoleTerminalLaunchMode | str | None) -> base_cfg.ConsoleTerminalLaunchMode:
    if mode is None:
        return base_cfg.LAUNCH.console_terminal_mode
    return mode if isinstance(mode, base_cfg.ConsoleTerminalLaunchMode) else base_cfg.ConsoleTerminalLaunchMode(mode)


def _clear_requested_ports(kill_ports: int | list[int] | None, title: str) -> None:
    if not kill_ports:
        return
    for port in [kill_ports] if isinstance(kill_ports, int) else kill_ports:
        prepare_service_port(port, title)


def _child_environment(env: Mapping[str, str | None] | None) -> dict[str, str]:
    """Caller overrides (None unsets) plus a project-local TEMP/TMP/TMPDIR."""
    child_env = os.environ.copy()
    for key, value in (env or {}).items():
        if value is None:
            child_env.pop(key, None)
        else:
            child_env[key] = value
    for name in ("TEMP", "TMP", "TMPDIR"):
        child_env[name] = str(base_cfg.LAUNCH.temp_dir)
    return child_env


def _powershell_launch_cmd(cmd: list[str], title: str, log_file: str | None) -> list[str]:
    quoted = " ".join("'" + part.replace("'", "''") + "'" for part in cmd)
    title_literal = "'" + title.replace("'", "''") + "'"
    ps_command = f"$Host.UI.RawUI.WindowTitle = {title_literal}; Write-Host {title_literal}; & {quoted}"
    if log_file:
        log_literal = "'" + log_file.replace("'", "''") + "'"
        ps_command += f" 2>&1 | Tee-Object -FilePath {log_literal}"
    return ["powershell.exe", "-NoProfile", "-NoExit", "-Command", ps_command]


def _merge_streams(
    mode: base_cfg.ConsoleTerminalLaunchMode, capture: TextIO | None
) -> tuple[TextIO | None, TextIO | None]:
    """MERGE runs headless. An opened log_file replaces the inherited console."""
    if mode != base_cfg.ConsoleTerminalLaunchMode.MERGE:
        return None, None
    if capture is None:
        return sys.stdout, sys.stderr
    return capture, capture


def _bind_job(proc: subprocess.Popen[Any], mode: base_cfg.ConsoleTerminalLaunchMode, bind_job: bool) -> None:
    """Join the launcher's kill-on-close job, unless this launch is meant to outlive it.

    - SPLIT_INDEPENDENT: no job object, so the process outlives this launcher and every other terminal by
      design. An owned launch passes `bind_job=True` and joins it anyway
    - On POSIX the binding happens at spawn through a parent-death signal, so the assignment here is a no-op
    """
    if mode == base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT and not bind_job:
        return
    try:
        assign_process_to_job(proc.pid)
    except OSError:
        kill_process_tree(proc.pid)
        proc.wait(timeout=10)
        raise


def launch_process(
    cmd: list[str],
    title: str,
    cwd: str | None = None,
    kill_ports: int | list[int] | None = None,
    report_vram: bool = False,
    extra_args: list[str] | None = None,
    mode: base_cfg.ConsoleTerminalLaunchMode | str | None = None,
    log_file: str | None = None,
    env: Mapping[str, str | None] | None = None,
    bind_job: bool = False,
) -> subprocess.Popen[Any]:
    """Prepare the service ports for a new process.

    - kill_ports: service ports are prepared according to the configured
      existing-service policy before the new process starts
    - log_file: capture stdout+stderr directly in MERGE mode. Other Windows
      modes mirror them through PowerShell Tee-Object in their own window
    - the child's TEMP/TMP/TMPDIR point inside the project, so a sandboxed
      shell that denies the system temp directory cannot abort the child
    - bind_job: an owned launch is bound to the launcher even in
      SPLIT_INDEPENDENT, so it is stopped with the launcher's services. Leave
      it off for services the user starts and expects to outlive the launcher.
      On POSIX a bound launch dies with the launcher through a parent-death
      signal set at spawn, matching the Windows job. Independent launches
      carry no such signal on either OS

    the POSIX counterpart of a new console: split modes lead their own session
      and process group, which is also what the group kill later targets
    """
    resolved = _launch_mode(mode)
    full_cmd = [*cmd, *(extra_args or [])]
    _clear_requested_ports(kill_ports, title)

    vram_before = get_gpu_memory_snapshot() if report_vram else None
    new_console = sys.platform == "win32" and resolved != base_cfg.ConsoleTerminalLaunchMode.MERGE
    separate_session = sys.platform != "win32" and resolved != base_cfg.ConsoleTerminalLaunchMode.MERGE

    base_cfg.LAUNCH.temp_dir.mkdir(parents=True, exist_ok=True)
    prune_stale_temp()

    launch_cmd = _powershell_launch_cmd(full_cmd, title, log_file) if new_console else full_cmd
    child_env = _child_environment(env)

    with contextlib.ExitStack() as stack:
        capture = None
        if resolved == base_cfg.ConsoleTerminalLaunchMode.MERGE and log_file:
            capture = stack.enter_context(open(log_file, "w", encoding="utf-8"))
        output, error_output = _merge_streams(resolved, capture)
        bound = resolved != base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT or bind_job
        session_kwargs: dict[str, Any] = {}
        if separate_session:
            session_kwargs["start_new_session"] = True
        elif sys.platform == "win32":
            session_kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE if new_console else 0
        if sys.platform != "win32" and bound:
            session_kwargs["preexec_fn"] = _set_parent_death_signal
        proc = subprocess.Popen(
            launch_cmd, cwd=cwd, env=child_env, stdout=output, stderr=error_output, **session_kwargs
        )

    _bind_job(proc, resolved, bind_job)
    if report_vram:
        report_vram_usage_async(title, proc.pid, vram_before, log_file=log_file)
    return proc


def launch_module(
    module: str, title: str, mode: base_cfg.ConsoleTerminalLaunchMode | None = None, extra_args: list[str] | None = None
) -> subprocess.Popen[Any]:
    return launch_process(
        [sys.executable, "-m", module], title=title, cwd=str(project_cfg.BASE_DIR), mode=mode, extra_args=extra_args
    )


def wait_for_exit(proc: subprocess.Popen[Any]) -> None:
    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\n[launcher] interrupted, terminating...")
        stop_process(proc, "launcher", graceful=True)


def run_console_launcher(launch: Callable[..., subprocess.Popen[Any]]) -> None:
    """Run one launcher in the merged console terminal and wait, so a crash stays visible."""
    proc = launch(extra_args=sys.argv[1:], mode=base_cfg.ConsoleTerminalLaunchMode.MERGE)
    wait_for_exit(proc)


def print_ready(tag: str, port: int | str, args: list[str] | None = None, **config: object) -> None:
    """Standard startup line: port, full CLI command, and config details.

    - args: the exact command being spawned (exe + all CLI args).
    """
    print(f"[{tag}] running on port {port}")
    if args:
        print(f"[{tag}] args: {' '.join(args)}")
    if config:
        details = ", ".join(f"{k}={v}" for k, v in config.items())
        print(f"[{tag}] config: {details}")


def _format_setting(value: object) -> str:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (set, frozenset)):
        return repr(sorted(map(str, value)))
    return repr(value)


def print_settings(tag: str, label: str, settings: object, off: bool = False) -> None:
    """Dump a settings dataclass at startup.

    - 'label: off' when disabled, otherwise every field as key=value.
    """
    if off:
        print(f"[{tag}] {label}: off")
        return
    values = (
        settings.items()
        if isinstance(settings, Mapping)
        else ((name, getattr(settings, name)) for name in getattr(settings, "__dataclass_fields__", {}))
    )
    fields = ", ".join(f"{name}={_format_setting(value)}" for name, value in values)
    print(f"[{tag}] {label}: {fields}")


def trigger_preload(
    enabled: bool,
    tag: str,
    url: str,
    payload: dict[str, object],
    on_success: Callable[[], None] | None = None,
    background: bool = True,
    ready_url: str | None = None,
) -> None:
    if not enabled:
        return

    def _preload_task():
        headers = {"Content-Type": "application/json"}
        budget = base_cfg.LAUNCH.warmup_policy.request_timeout_s

        for _ in range(base_cfg.LAUNCH.warmup_policy.attempts):
            try:
                if ready_url and not http_ready(ready_url, timeout=budget, strict=True):
                    time.sleep(base_cfg.LAUNCH.warmup_policy.retry_interval_s)
                    continue
                response = requests.post(url, json=json.loads(json.dumps(payload)), headers=headers, timeout=budget)
                if backend_unavailable(response.status_code):
                    time.sleep(base_cfg.LAUNCH.warmup_policy.retry_interval_s)
                    continue
                response.raise_for_status()
            except (requests.ConnectionError, requests.Timeout):
                time.sleep(base_cfg.LAUNCH.warmup_policy.retry_interval_s)
                continue
            if on_success:
                on_success()
            print(f"[{tag}] Warmup complete")
            break
        else:
            raise TimeoutError(f"[{tag}] Warmup failed after {base_cfg.LAUNCH.warmup_policy.attempts} attempts")

    if background:
        threading.Thread(target=_preload_task, daemon=True).start()
    else:
        _preload_task()
