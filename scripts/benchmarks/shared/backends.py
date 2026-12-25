"""Shared benchmark backend ownership. Healthy instances are reused and never stopped here."""

import argparse
import os
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from scripts.benchmarks.shared.paths import RunPaths
from scripts.benchmarks.shared.resources import BenchmarkResources
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.launchers.koboldcpp import external_llm, kobold
from scripts.launchers.sdcpp import proxy as sdcpp_proxy
from scripts.launchers.speech.both.audiocpp import audiocpp_proxy
from scripts.shared.execution_context import require_native_execution
from scripts.shared.platform import api as platform_api
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready, wait_ready

NATIVE_BACKENDS = {"kobold": "koboldcpp", "image": "sdcpp", "audio": "audiocpp"}


def kobold_port() -> int:
    value = speech_cfg.KOBOLDCPP_KCPPS_ARGS["port"]
    if not isinstance(value, int):
        raise TypeError("Kobold port must be an integer")
    return value


def listening(port: int) -> bool:
    return launch_util.port_listening(port)


def ports(backend: str) -> tuple[int, ...]:
    if backend not in ("kobold", "audio", "image"):
        raise ValueError(f"Unknown benchmark backend: {backend}")
    if backend == "kobold":
        return (kobold_port(),)
    service = speech_cfg.AUDIOCPP_SERVICE if backend == "audio" else base_cfg.SDCPP_SERVICE
    return service.port, service.internal_port


def require_free(backend: str, *, is_listening: Callable[[int], bool] | None = None) -> None:
    check = listening if is_listening is None else is_listening
    occupied = [port for port in ports(backend) if check(port)]
    if occupied:
        raise RuntimeError(f"{backend} ports already occupied: {occupied}; existing services will not be replaced")


def worker(backend: str, usage_profile: str = "standalone", llm: str = "kobold") -> None:
    """Explicit measured requests replace automatic warmups in this probe only."""
    require_free(backend)
    base_cfg.LAUNCH.console_terminal_mode = base_cfg.ConsoleTerminalLaunchMode.MERGE
    speech_cfg.AUDIOCPP_SERVICE.warmup = False
    base_cfg.SDCPP_SERVICE.warmup = False
    if backend in ("audio", "image") and usage_profile == "shared":
        sys.argv = [sys.argv[0], "--usage-profile", "shared"]
    if backend == "audio":
        audiocpp_proxy.main()
    elif backend == "image":
        sdcpp_proxy.main()
    else:
        kobold.LOG_DIR.mkdir(parents=True, exist_ok=True)
        if llm == "external":
            external_llm.start(kobold.LOG_DIR / "llamacpp_external_probe.log")
        process = launch_util.launch_process(
            kobold.server_command(usage_profile, no_model=llm == "external"),
            title="Kobold VRAM probe",
            cwd=str(project_cfg.SCRIPTS_DIR),
            mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        )
        process.wait()
        if process.returncode:
            raise RuntimeError(f"Kobold exited with {process.returncode}")


def start(
    backend: str,
    paths: RunPaths,
    owned: list[subprocess.Popen[Any]],
    usage_profile: str = "standalone",
    llm: str = "kobold",
) -> None:
    require_free(backend)
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env.update(
        PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", AI_LOGS_DIR=str(paths.logs), AI_OUTPUT_DIR=str(paths.artifacts)
    )
    with (paths.logs / f"{backend}.log").open("wb") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "scripts.benchmarks.shared.backends",
                "--worker",
                backend,
                "--usage-profile",
                usage_profile,
                "--llm",
                llm,
            ],
            cwd=project_cfg.BASE_DIR,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            **platform_api.background_process_options(),
        )
    owned.append(process)
    launch_util.assign_process_to_job(process.pid)
    url = ready_url(NATIVE_BACKENDS[backend], ports(backend)[0])
    wait_ready(
        lambda: http_ready(url, strict=True),
        90,
        label=f"{backend} (log: {paths.logs / (backend + '.log')})",
        process=process,
        interval=0.5,
    )
    print(f"[READY] {backend}, pid {process.pid}", flush=True)


@dataclass(frozen=True)
class SessionSeams:
    native_context: Callable[[str], dict[str, Any]] | None = None
    resources: Callable[..., Any] | None = None
    listening_ids: Callable[[int], list[int]] | None = None
    probing: Callable[..., bool] | None = None
    starter: Callable[..., None] | None = None
    kill: Callable[[int], Any] | None = None
    free: Callable[[str], None] | None = None
    is_listening: Callable[[int], bool] | None = None
    llama_running: Callable[[], bool] | None = None


@contextmanager
def _backend_sessions(
    run: RunPaths, backends: tuple[str, ...], start_missing: bool = True, *, seams: SessionSeams | None = None
):
    active = SessionSeams() if seams is None else seams
    read_context = require_native_execution if active.native_context is None else active.native_context
    monitor_factory = BenchmarkResources if active.resources is None else active.resources
    listening_ids = launch_util.listening_process_ids if active.listening_ids is None else active.listening_ids
    context = dict(read_context("Live backend benchmark"))
    with monitor_factory(run, context) as memory, owned_backend_sessions(run, backends, start_missing, seams=active):
        for backend in backends:
            memory.watch_backend(backend, listening_ids(ports(backend)[0]))
        memory.stage = "ready"
        try:
            yield memory
        finally:
            memory.stage = "cleanup"


@contextmanager
def owned_backend_sessions(
    run: RunPaths, backends: tuple[str, ...], start_missing: bool, *, seams: SessionSeams | None = None
):
    """Lifecycle primitive for probes that supply their own mandatory resource monitor.

    Refuse occupied unhealthy services before starting anything. Never clear user ports.
    one stubborn process must not leave the rest of the owned set running
    """
    active = SessionSeams() if seams is None else seams
    probe = http_ready if active.probing is None else active.probing
    starter = start if active.starter is None else active.starter
    killer = launch_util.kill_process_tree if active.kill is None else active.kill
    is_listening = listening if active.is_listening is None else active.is_listening
    free = (lambda backend: require_free(backend, is_listening=is_listening)) if active.free is None else active.free
    llama_running = launch_util.llama_server_running if active.llama_running is None else active.llama_running
    owned: list[subprocess.Popen[Any]] = []
    try:
        missing = []
        for backend in backends:
            url = ready_url(NATIVE_BACKENDS[backend], ports(backend)[0])
            if probe(url, strict=True):
                print(f"[REUSE] {backend}", flush=True)
            else:
                missing.append(backend)
        if missing and not start_missing:
            raise RuntimeError(f"Missing/unhealthy backends: {missing}; automatic startup is disabled")
        for backend in missing:
            free(backend)
        if "kobold" in missing and llama_running():
            raise RuntimeError("Local llama-server is active; confirm session safety before starting Kobold")
        with ThreadPoolExecutor(max_workers=max(1, len(missing))) as pool:
            futures = [pool.submit(starter, backend, run, owned) for backend in missing]
            for future in futures:
                future.result()
        yield
    finally:
        for process in reversed(owned):
            if process.poll() is None:
                killer(process.pid)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                continue


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=("kobold", "audio", "image"), required=True)
    parser.add_argument("--usage-profile", choices=("standalone", "shared"), default="standalone")
    parser.add_argument("--llm", choices=("kobold", "external"), default="kobold")
    args = parser.parse_args()
    sys.argv = [sys.argv[0]]
    worker(args.worker, args.usage_profile, args.llm)


if __name__ == "__main__":
    main()
