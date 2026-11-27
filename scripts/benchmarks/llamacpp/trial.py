"""Shared llama.cpp benchmark trial: free-session guard, speculative config and server lifetime.

- The speculation runners (benchmark_ngram, benchmark_speedbench, benchmark_specspeed) and the profile
  benchmark repeat this block verbatim; keeping it here is the single owner.
"""

import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from scripts.benchmarks.shared.reporting import BENCHMARK_REASONING_EFFORT
from scripts.launchers import launch_util
from scripts.launchers import launcher_config as cfg
from scripts.launchers.llamacpp.llamacpp import LlamaConfig
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.shared.services.process import stop_owned
from scripts.shared.wait import http_ready, wait_ready


class RunningServer(NamedTuple):
    """One live trial server: its base URL, the command that started it, and the process."""

    base_url: str
    command: list[str]
    process: subprocess.Popen[bytes]


def await_http(base_url: str, process: subprocess.Popen[bytes], timeout: float) -> None:
    """llama.cpp answers /health once it can serve; this run's process ends the wait if it dies."""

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
    """A trial LlamaConfig whose profile extra_args are the base profile plus the candidate options."""
    trial = LlamaConfig(ini_overrides={**options, "fit": "off", "reasoning-effort": BENCHMARK_REASONING_EFFORT})
    trial.profile = replace(conf.profile, extra_args={**conf.profile.extra_args, **options})
    return trial


@contextmanager
def running_server(
    trial: LlamaConfig,
    log: Path,
    *,
    title: str,
    guard: bool = True,
    alias: str | None = None,
    ready_timeout: float | None = None,
    wait: bool = True,
) -> Iterator[RunningServer]:
    """Launch one llama.cpp server, wait for readiness, and always tear it down.

    Yields (base_url, command, process). `guard` refuses an occupied test session; `alias`
    rewrites the --alias argument; `wait=False` hands the server over before it is ready, for a
    caller that samples the process while it starts; the tree is killed even on failure.
    """
    command = trial.build_cmd(log)
    if alias is not None:
        command[command.index("--alias") + 1] = alias
    if guard and (launch_util.llama_server_running() or launch_util.port_listening(trial.port)):
        raise RuntimeError("Existing llama.cpp session retained; benchmark requires a free test session")
    process = launch_util.launch_process(
        command,
        title=title,
        cwd=str(trial.build_dir),
        kill_ports=trial.port,
        mode=cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log),
        env=gpu_selection.resolve_env(trial.build_env),
    )
    base = f"http://127.0.0.1:{trial.port}"
    try:
        if wait:
            await_http(base, process, ready_timeout or cfg.LLAMACPP_SERVICE.ready_timeout_s)
        yield RunningServer(base, command, process)
    finally:
        stop_server(process)
