"""Shared llama.cpp benchmark trial: free-session guard, speculative config and server lifetime.

- The speculation runners (benchmark_ngram, benchmark_speedbench, benchmark_specspeed) and the profile
  benchmark repeat this block verbatim. Keeping it here is the single owner.
"""

import copy
import json
import subprocess
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple

import requests

from scripts.benchmarks.shared.reporting import BENCHMARK_REASONING_EFFORT
from scripts.config import launcher_base as base_cfg
from scripts.launchers import launch_util
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.shared.services.native import StartupSeams
from scripts.launchers.shared.services.process import stop_owned
from scripts.shared.execution_context import require_native_execution
from scripts.shared.wait import http_ready, wait_ready


class RunningServer(NamedTuple):
    """One live trial server: its base URL, the command that started it, and the process."""

    base_url: str
    command: list[str]
    process: subprocess.Popen[bytes]


type JsonPost = Callable[[str, Mapping[str, object], float], dict[str, Any]]


@dataclass(frozen=True)
class RunSeams(StartupSeams):
    require_native: Callable[[str], None] | None = None


def post_json(url: str, payload: Mapping[str, object], timeout: float) -> dict[str, Any]:
    """POST one JSON body and return the decoded object, with the caller's request budget."""
    response = requests.post(
        url, data=json.dumps(dict(payload)), headers={"Content-Type": "application/json"}, timeout=timeout
    )
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object response")
    return body


def await_http(base_url: str, process: subprocess.Popen[bytes], timeout: float) -> None:
    """llama.cpp answers /health once it can serve. This run's process ends the wait if it dies."""

    wait_ready(
        lambda: http_ready(base_url + "/health", timeout=2),
        timeout,
        label=f"llama-server at {base_url}",
        process=process,
        interval=1,
    )


def stop_server(process: subprocess.Popen[bytes]) -> None:
    """Close an owned trial server, letting it shut down before the tree is killed."""
    stop_owned(process, timeout=10, graceful=True)


def require_free_session(message: str = "Stop the existing llama-server before running the comparison") -> None:
    if launch_util.llama_server_running():
        raise RuntimeError(message)


def speculation_config(conf: LlamaConfig, options: dict[str, str]) -> LlamaConfig:
    """Copy one configured trial, changing speculation without losing its build, port or INI overrides."""
    trial = copy.copy(conf)
    trial.profile = replace(conf.profile, extra_args={**conf.profile.extra_args, **options})
    trial.ini_overrides = {
        **conf.ini_overrides,
        **options,
        "fit": "off",
        "reasoning-effort": BENCHMARK_REASONING_EFFORT,
    }
    return trial


def launch_server(
    conf: LlamaConfig, command: list[str], log: Path, title: str, kill_ports: int | list[int] | None = None
) -> subprocess.Popen[bytes]:
    """Launch one llama.cpp server process with the benchmark environment and merged log."""
    return launch_util.launch_process(
        command,
        title=title,
        cwd=str(conf.build_dir),
        kill_ports=kill_ports,
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log),
        env=gpu_selection.resolve_env(conf.build_env),
    )


@contextmanager
def running_server(
    trial: LlamaConfig,
    log: Path,
    title: str,
    guard: bool = True,
    alias: str | None = None,
    ready_timeout: float | None = None,
    wait: bool = True,
    *,
    seams: RunSeams | None = None,
) -> Iterator[RunningServer]:
    """Launch one llama.cpp server, wait for readiness, and always tear it down.

    Yields (base_url, command, process). `guard` refuses an occupied test session. `alias`
    rewrites the --alias argument. `wait=False` hands the server over before it is ready, for a
    caller that samples the process while it starts. The tree is killed even on failure.
    """
    active = RunSeams() if seams is None else seams
    require_native = require_native_execution if active.require_native is None else active.require_native
    llama_running = launch_util.llama_server_running if active.llama_running is None else active.llama_running
    port_open = launch_util.port_listening if active.port_open is None else active.port_open
    launcher = launch_server if active.launch is None else active.launch
    await_ready = await_http if active.wait is None else active.wait
    stopper = stop_server if active.stop is None else active.stop
    require_native("llama.cpp benchmark")
    command = trial.build_cmd(log)
    if alias is not None:
        command[command.index("--alias") + 1] = alias
    if guard and (llama_running() or port_open(trial.port)):
        raise RuntimeError("Existing llama.cpp session retained; benchmark requires a free test session")
    process = launcher(trial, command, log, title=title, kill_ports=trial.port)
    base = f"http://127.0.0.1:{trial.port}"
    try:
        if wait:
            await_ready(base, process, ready_timeout or base_cfg.LLAMACPP_SERVICE.ready_timeout_s)
        yield RunningServer(base, command, process)
    finally:
        stopper(process)
