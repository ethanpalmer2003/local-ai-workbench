"""Lazy PolyStrata proxy: keeps 8080 listening and starts a visible PolyStrata terminal on demand."""

import argparse
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any, ClassVar

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared import contexts
from scripts.launchers import launch_util, polystrata_lazy
from scripts.launchers.proxy_lazy import LazyBackend, LazyHandler, serve_lazy_proxy

TAG = "polystrata-proxy"
TITLE = "PolyStrata Proxy"
MODULE = "scripts.launchers.polystrata_proxy"
DEFAULT_UNLOAD_WAIT_S = 90.0
UNLOAD_PATHS = frozenset({"/unload", "/v1/unload", "/v1/models/unload", "/api/models/unload"})


def _running() -> bool:
    """Whether the public port already has a PolyStrata proxy listener."""
    return launch_util.backend_running(int(coding_clients.POLYSTRATA_SERVICE.port))


def start(
    *, port: int | None = None, log_file: str | None = None, launch: Callable[..., subprocess.Popen[Any]] | None = None
) -> subprocess.Popen[Any]:
    """Run the hidden listener with a visible PolyStrata backend on demand."""
    extra_args = ["--port", str(port)] if port is not None else []
    if launch is not None:
        return launch(MODULE, TITLE, extra_args=extra_args, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE)
    if log_file is None:
        return launch_util.launch_module(
            MODULE, TITLE, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE, extra_args=extra_args
        )
    return launch_util.launch_process(
        [sys.executable, "-m", MODULE, *extra_args],
        title=TITLE,
        cwd=str(project_cfg.BASE_DIR),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=log_file,
    )


class Backend(LazyBackend):
    """PolyStrata server process behind the hidden proxy listener."""

    def __init__(self, port: int, idle_timeout_s: int) -> None:
        super().__init__(
            port,
            idle_timeout_s,
            tag=TAG,
            name="PolyStrata",
            stopped_message="PolyStrata terminal closed",
            idle_message="closing PolyStrata terminal",
        )

    def health_extra(self) -> dict[str, Any]:
        return {"model": coding_clients.POLYSTRATA_MODEL_NAME}

    def unload_extra(self) -> dict[str, Any]:
        return {"model": coding_clients.POLYSTRATA_MODEL_NAME}

    def models_payload(self) -> dict[str, Any]:
        context = int(contexts.REPO_WORK)
        entry = {
            "id": coding_clients.POLYSTRATA_MODEL_NAME,
            "object": "model",
            "name": "Qwen4",
            "status": {"value": "loaded" if self.loaded else "unloaded"},
            "max_model_len": context,
            "context_length": context,
            "max_context_length": context,
            "meta": {"n_ctx": context},
            "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        }
        return {"object": "list", "data": [entry]}

    def _start(self) -> None:
        print(f"[{TAG}] starting PolyStrata Qwen4 in a visible terminal on port {self.port}", flush=True)
        self._proc = polystrata_lazy.launch(port=self.port, mode=base_cfg.ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT)
        deadline = time.monotonic() + coding_clients.POLYSTRATA_SERVICE.startup_timeout_s
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"PolyStrata backend exited with code {self._proc.returncode}")
            try:
                response = requests.get(f"http://127.0.0.1:{self.port}/health", timeout=2)
            except requests.RequestException:
                response = None
            if response is not None and response.ok:
                return
            time.sleep(0.5)
        self._stop()
        raise TimeoutError("PolyStrata backend did not become ready")


class Handler(LazyHandler):
    tag = TAG
    default_unload_wait_s: ClassVar[float] = DEFAULT_UNLOAD_WAIT_S
    models_paths: ClassVar[tuple[str, ...]] = ("/v1/models", "/models")
    unload_paths: ClassVar[frozenset[str]] = UNLOAD_PATHS


def backend_for_service(internal_port: int | None = None, idle_timeout_s: int | None = None) -> Backend:
    """Build the PolyStrata backend for Workbench's in-process lazy listener."""
    service = coding_clients.POLYSTRATA_SERVICE
    return Backend(
        service.internal_port if internal_port is None else internal_port,
        service.idle_timeout_s if idle_timeout_s is None else idle_timeout_s,
    )


def main() -> None:
    service = coding_clients.POLYSTRATA_SERVICE
    parser = argparse.ArgumentParser(
        description="Lazy PolyStrata proxy: starts the visible PolyStrata backend on the first real request."
    )
    parser.add_argument("--port", type=int, default=service.port)
    parser.add_argument("--idle-timeout-s", type=int, default=service.idle_timeout_s)
    args = parser.parse_args()
    backend = backend_for_service(service.internal_port, args.idle_timeout_s)
    print(f"[{TAG}] model '{coding_clients.POLYSTRATA_MODEL_NAME}' is lazy on port {args.port}", flush=True)
    serve_lazy_proxy(Handler, backend, service.listen_ip, args.port, service.internal_port, TAG)


if __name__ == "__main__":
    main()
