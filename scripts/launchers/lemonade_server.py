"""Lemonade Server startup, and the config patch that points it at our own weights.

Lemonade waits up to 600 s for the llama.cpp server it wraps, and a first request is what
  usually triggers that load. Loading explicitly keeps the wait short and visible
"""

import json
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import requests

from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.launchers import launch_util
from scripts.shared.io import atomic
from scripts.shared.wait import http_ready, wait_ready

HEALTH_ROUTE = "/api/v0/health"
LOAD_ROUTE = "/api/v1/load"
LOG_DIR = project_cfg.component("lemonade_server").logs_dir
LOAD_TIMEOUT_S = 180.0


def server_command(port: int | None = None) -> list[str]:
    return [str(speech_cfg.LEMONADE_SERVICE.exe), "--port", str(port or speech_cfg.LEMONADE_SERVICE.port)]


def health_url(port: int | None = None) -> str:
    return f"http://127.0.0.1:{port or speech_cfg.LEMONADE_SERVICE.port}{HEALTH_ROUTE}"


@contextmanager
def run_config(models_dir: Path, port: int | None = None) -> Iterator[None]:
    """Serve this run's weights on this run's port, then restore the user's settings.

    our GGUF tree, so a comparison loads the same weights every backend does

    one server per run: a fixed websocket port would collide with an existing one
    """
    path = speech_cfg.LEMONADE_SERVICE.config
    original = path.read_text(encoding="utf-8")
    settings = json.loads(original)
    if not isinstance(settings, dict):
        raise ValueError("Expected a JSON object")
    settings.update(
        {
            "port": port or speech_cfg.LEMONADE_SERVICE.port,
            "extra_models_dir": str(models_dir),
            "websocket_port": "auto",
        }
    )
    atomic.write_text(path, json.dumps(settings, indent=2) + "\n")
    try:
        yield
    finally:
        atomic.write_text(path, original)


def _answers(port: int) -> bool:
    try:
        return http_ready(health_url(port), timeout=2, strict=True)
    except (requests.HTTPError, requests.RequestException):
        return False


def ready(
    port: int | None = None, timeout_s: float | None = None, *, process: subprocess.Popen[Any] | None = None
) -> bool:
    """Bool form of wait_ready: an adapter asking whether the service can take work."""
    served = port or speech_cfg.LEMONADE_SERVICE.port
    budget = timeout_s if timeout_s is not None else speech_cfg.LEMONADE_SERVICE.startup_timeout_s
    try:
        wait_ready(
            lambda: launch_util.port_listening(served) and _answers(served),
            budget,
            label="Lemonade",
            process=process,
            interval=0.5,
        )
        return True
    except TimeoutError:
        return False


def new_log_path() -> Path:
    return LOG_DIR / f"lemonade_{time.strftime('%Y%m%d-%H%M%S')}.log"


def start(models_dir: Path, port: int | None = None, owned: bool = False) -> tuple[subprocess.Popen[Any], Path]:
    """Start the server on this run's weights. The caller stops it.

    owned: a benchmark owns this server, so it joins the launcher's kill-on-close job and
    cannot outlive the run that started it.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = new_log_path()
    process = launch_util.launch_process(
        server_command(port),
        title="Lemonade Server",
        cwd=str(project_cfg.SCRIPTS_DIR),
        report_vram=True,
        log_file=str(log_path),
        bind_job=owned,
    )
    if not ready(port, process=process):
        launch_util.kill_process_tree(process.pid)
        raise TimeoutError(f"Lemonade Server did not answer {health_url(port)}; see {log_path}")
    return process, log_path


def stop(process: subprocess.Popen[Any], port: int | None = None) -> None:
    launch_util.kill_process_tree(process.pid, ports=port or speech_cfg.LEMONADE_SERVICE.port)


def health(port: int | None = None) -> dict[str, Any]:
    """The server's own view of what is loaded and whether each wrapped backend is ready."""
    url = f"http://127.0.0.1:{port or speech_cfg.LEMONADE_SERVICE.port}{HEALTH_ROUTE}"
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    value = response.json()
    return value if isinstance(value, dict) else {}


def loaded(port: int | None = None) -> list[dict[str, Any]]:
    return [row for row in health(port).get("all_models_loaded") or [] if isinstance(row, dict)]


def load(model: str, port: int | None = None, timeout_s: float | None = None) -> dict[str, Any]:
    """Load one model by name and wait for its backend, instead of stalling inside a first request."""
    served = port or speech_cfg.LEMONADE_SERVICE.port
    requests.post(f"http://127.0.0.1:{served}{LOAD_ROUTE}", json={"model_name": model}, timeout=60).raise_for_status()
    deadline = time.monotonic() + (timeout_s if timeout_s is not None else LOAD_TIMEOUT_S)
    while time.monotonic() < deadline:
        for row in loaded(served):
            if row.get("backend_health") == "ready" and row.get("model_name") == model:
                return row
        time.sleep(0.5)
    raise TimeoutError(
        f"Lemonade loaded {model} but its backend never reported ready within "
        f"{timeout_s if timeout_s is not None else LOAD_TIMEOUT_S:.0f}s"
    )
