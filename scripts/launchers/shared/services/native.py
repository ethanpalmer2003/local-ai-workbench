"""Health-checked, task-owned native process startup."""

import contextlib
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers.shared.services.process import stop_owned
from scripts.shared.wait import http_ready, wait_ready


@dataclass(frozen=True)
class StartupSeams:
    llama_running: Callable[[], bool] | None = None
    port_open: Callable[[int], bool] | None = None
    launch: Callable[..., Any] | None = None
    wait: Callable[..., Any] | None = None
    stop: Callable[..., Any] | None = None
    report: Callable[..., Any] | None = None
    logs_dir: Path | None = None


SpawnObserver = Callable[[subprocess.Popen[Any]], None]
_SPAWN_OBSERVERS: list[SpawnObserver] = []
_SPAWN_LOCK = threading.Lock()


@contextlib.contextmanager
def _observe_spawns(observer: SpawnObserver) -> Iterator[None]:
    """Call observer with each process launched while this context is active."""
    with _SPAWN_LOCK:
        _SPAWN_OBSERVERS.append(observer)
    try:
        yield
    finally:
        with _SPAWN_LOCK:
            _SPAWN_OBSERVERS.remove(observer)


def _notify_spawned(process: subprocess.Popen[Any]) -> None:
    with _SPAWN_LOCK:
        observers = list(_SPAWN_OBSERVERS)
    for observer in observers:
        observer(process)


def service_url(port: int) -> str:
    """The loopback base URL every project service answers on."""
    return f"http://127.0.0.1:{port}"


def service_ready(port: int, path: str = "/health", strict: bool = False) -> bool:
    """Whether the service on this port answers its health path. One owner for the probe."""
    return http_ready(service_url(port) + path, strict=strict)


def matches(command: list[str]) -> bool:

    return any(
        process.info["exe"]
        and process.info["cmdline"]
        and Path(process.info["exe"]).resolve() == Path(command[0]).resolve()
        and process.info["cmdline"][1:] == command[1:]
        for process in psutil.process_iter(["exe", "cmdline"])
    )


def lazy_proxy_running(port: int) -> bool:
    """True for a Workbench-hosted or standalone lazy proxy that should be reused as-is."""
    try:
        response = requests.get(f"http://127.0.0.1:{port}/health", timeout=0.5)
        payload = response.json()
    except (requests.RequestException, ValueError):
        return False
    return (
        response.ok
        and isinstance(payload, dict)
        and payload.get("status") == "ok"
        and payload.get("backend") in ("loaded", "unloaded")
    )


def start_server(
    command: list[str],
    files: Sequence[Path],
    port: int,
    title: str,
    ready: Callable[[], bool],
    matching: Callable[[], bool],
    timeout: int = 120,
    env: Mapping[str, str | None] | None = None,
    component_key: str = "shared",
    cwd: str | None = None,
    *,
    seams: StartupSeams | None = None,
) -> subprocess.Popen[Any] | None:
    """Never stop an existing service: reuse it when it matches, otherwise.

      refuse. Port clearing belongs to explicit launcher opt-in, not a
      health-checked startup path (which tests and Pi sessions share).
    the exit status is the only evidence a server that died before answering leaves
    """
    active = StartupSeams() if seams is None else seams
    is_open = launch_util.port_listening if active.port_open is None else active.port_open
    launch = launch_util.launch_process if active.launch is None else active.launch
    wait = wait_ready if active.wait is None else active.wait
    stop = stop_owned if active.stop is None else active.stop
    report = launch_util.report_exit if active.report is None else active.report
    if ready():
        if matching():
            print(f"[INFO] Reusing healthy {title} on port {port}")
            return None
        raise RuntimeError(f"Existing {title} on port {port} does not match this launch; preserving it")
    if is_open(port):
        raise RuntimeError(f"Port {port} is occupied; existing {title} session is preserved")
    for file in files:
        if not file.is_file():
            raise FileNotFoundError(
                f"Service dependency missing: {file}; see {project_cfg.repo_relative(project_cfg.SPEECH_ASR_README)}"
            )
    logs = project_cfg.component(component_key).logs_dir if active.logs_dir is None else active.logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    process = launch(
        command,
        title,
        cwd=cwd or str(Path(command[0]).parent),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(logs / f"{title.lower().replace(' ', '-')}_{time.time_ns()}.log"),
        env=env,
    )
    _notify_spawned(process)
    try:
        wait(ready, timeout, label=f"{title}; logs: {logs}", process=process)
    except BaseException:
        report(process, title)
        stop(process, title=title)
        raise
    return process
