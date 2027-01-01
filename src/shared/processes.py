"""Process ownership, listener inspection and backend readiness shared by every role."""

import subprocess
from collections.abc import Callable, Iterable
from typing import Any

import psutil

from src.config import launcher_base as base_cfg
from src.config import launcher_speech as speech_cfg
from src.shared.platform import api as platform_api
from src.shared.tables import render_table
from src.shared.wait import http_ready

ROUTES = {
    "llamacpp": "/health",
    "audiocpp": "/health",
    "sdcpp": "/v1/models",
    "koboldcpp_lite": "/health",
    "comfyui": "/health",
    "openwebui": "/health",
    "asr": "/health",
    "koboldcpp": "/api/v1/model",
    "strata": "/v1/models",
    "polystrata": "/v1/models",
}


assign_process_to_job = platform_api.assign_process_to_job
assign_current_process_to_job = platform_api.assign_current_process_to_job


def run_command(command: list[str], *, timeout: int = 900) -> tuple[int, str]:
    """Run one command and return its exit code with combined output or error text."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, str(error)
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def _pid_alive(pid: int) -> bool:
    """Whether pid is currently live on this target."""
    return platform_api.pid_alive(pid)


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
    """(port, pid) pairs for listeners on targets through the target native probe."""
    return platform_api.listening_pids(targets)


def listening_process_ids(port: int) -> list[int]:
    return sorted({int(pid) for _, pid in _listening_pids({str(port)})})


def listening_pids_by_port(ports: Iterable[int]) -> dict[int, list[int]]:
    """Every listener PID by port from one snapshot, instead of one scan per port."""
    requested = tuple(ports)
    pairs = _listening_pids({str(port) for port in requested})
    return {port: sorted({int(pid) for text, pid in pairs if int(text) == port}) for port in requested}


def describe_process(pid: int) -> str:
    """Human-readable owner for a pid, used when refusing to touch a listener."""
    try:
        info = psutil.Process(int(pid)).as_dict(attrs=["name", "exe", "cmdline"], ad_value=None)
    except (psutil.Error, OSError, ValueError):
        return "unknown owner"
    name = info.get("name") or info.get("exe") or "unknown"
    cmdline = " ".join(info.get("cmdline") or [])[:200]
    return f"{name} | {info.get('exe')} | {cmdline}"


def sweep_escaped_children(
    ports: int | list[int],
    since: float | None,
    known: set[int] | None = None,
    *,
    listening: Callable[[int], list[int]] | None = None,
    start_time: Callable[[int], float | None] | None = None,
    kill: Callable[[int], None] | None = None,
) -> list[int]:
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
    finder = listening_process_ids if listening is None else listening
    created_at = process_start_time if start_time is None else start_time
    stop = kill_process_tree if kill is None else kill
    targets = [ports] if isinstance(ports, int) else list(ports)
    killed: list[int] = []
    kinds: list[str] = []
    for port in targets:
        for pid in finder(port):
            started = created_at(pid)
            if started is None or started < since - 1.0:
                continue
            stop(pid)
            killed.append(pid)
            kinds.append("stopped remaining child" if known and pid in known else "swept escaped child")
    if killed:
        print(render_table([[kind, str(pid)] for kind, pid in zip(kinds, killed, strict=True)], ("kind", "pid")))
    return killed


def kill_process_tree(
    pid: int,
    ports: int | list[int] | None = None,
    *,
    start_time: Callable[[int], float | None] | None = None,
    descendants: Callable[[int], set[int]] | None = None,
    sweep_children: Callable[..., list[int]] | None = None,
    kill: Callable[..., None] | None = None,
) -> None:
    """Force-kill pid and its full descendant tree through the target primitive."""
    started = (process_start_time if start_time is None else start_time)(pid)
    known = (descendant_pids if descendants is None else descendants)(pid)
    sweep_fn = sweep_escaped_children if sweep_children is None else sweep_children

    def sweep() -> None:
        if ports:
            sweep_fn(ports, started, known)

    (platform_api.kill_process_tree if kill is None else kill)(pid, known, sweep, _pid_alive)


def kill_processes_on_ports(ports: int | list[int]) -> None:
    """Stop listeners on the requested ports and re-read them before claiming they are clear."""
    targets = {str(port) for port in ([ports] if isinstance(ports, int) else ports)}

    for pid in {pid for _, pid in _listening_pids(targets)}:
        platform_api.kill_process_for_port(int(pid), kill_process_tree, _pid_alive)

    still = {port for port, _ in _listening_pids(targets)}
    for port in sorted(targets):
        if port in still:
            print(f"[launcher] WARN: port {port} still listening", flush=True)
        else:
            print(f"[launcher] cleared port {port}", flush=True)


def kill_owned_processes_on_ports(
    ports: int | list[int],
    owned_pids: set[int] | list[int],
    *,
    listening: Callable[[int], list[int]] | None = None,
    kill: Callable[..., None] | None = None,
    describe: Callable[[int], str] | None = None,
) -> None:
    """Stop listeners only when this run spawned them, and refuse unowned ones by name."""
    owned = {int(pid) for pid in owned_pids}
    targets = [ports] if isinstance(ports, int) else list(ports)
    finder = listening_process_ids if listening is None else listening
    stop = kill_process_tree if kill is None else kill
    namer = describe_process if describe is None else describe
    refused: list[str] = []
    for port in targets:
        for pid in finder(port):
            if pid in owned:
                stop(pid, ports=port)
            else:
                refused.append(f"port {port} pid {pid} ({namer(pid)})")
    if refused:
        raise RuntimeError("Refusing to stop unowned listeners: " + "; ".join(refused))


def ready_url(backend: str, port: int, host: str = "127.0.0.1") -> str:
    return f"http://{host}:{port}{ROUTES[backend]}"


def backend_for_port(port: int) -> str:
    """Which backend answers on this port. KoboldCpp serves no /health, so a wrong guess reads as down."""
    if port in (base_cfg.SDCPP_SERVICE.port, base_cfg.SDCPP_SERVICE.internal_port):
        return "sdcpp"
    if port in (speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port, speech_cfg.KOBOLDCPP_PORT):
        return "koboldcpp"
    return "llamacpp"


def backend_running(
    port: int, timeout: float = 2.0, backend: str | None = None, *, get: Callable[..., Any] | None = None
) -> bool:
    """True if the backend's shared readiness route answers right now.

    - Generic check for any backend (llamacpp 9931, audiocpp 8889, sdcpp 1235,
      koboldcpp 5001, ports from the launcher settings)
    - Session-locality check for llamacpp: an agent that's still talking while
      this returns False is NOT being served by the local llama-server.
    """
    selected = backend or backend_for_port(port)
    return http_ready(ready_url(selected, port), timeout=timeout, get=get)


def llama_server_running(timeout: float = 2.0) -> bool:
    """backend_running(base_cfg.LLAMACPP_SERVICE.port). Kept as the named session-locality check."""
    return backend_running(base_cfg.LLAMACPP_SERVICE.port, timeout=timeout)
