"""Lemonade Server startup, and the config patch that points it at our own weights.

Lemonade waits up to 600 s for the llama.cpp server it wraps, and a first request is what
  usually triggers that load. Loading explicitly keeps the wait short and visible
"""

import json
import subprocess
import time
from collections.abc import Callable, Iterator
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


def _service(
    service: speech_cfg.LemonadeStartupServiceSettings | None = None,
) -> speech_cfg.LemonadeStartupServiceSettings:
    return speech_cfg.LEMONADE_SERVICE if service is None else service


def _server_command(
    port: int | None = None, *, service: speech_cfg.LemonadeStartupServiceSettings | None = None
) -> list[str]:
    selected = _service(service)
    return [str(selected.exe), "--port", str(port or selected.port)]


def _health_url(port: int | None = None, *, service: speech_cfg.LemonadeStartupServiceSettings | None = None) -> str:
    selected = _service(service)
    return f"http://127.0.0.1:{port or selected.port}{HEALTH_ROUTE}"


@contextmanager
def run_config(
    models_dir: Path, port: int | None = None, *, service: speech_cfg.LemonadeStartupServiceSettings | None = None
) -> Iterator[None]:
    """Serve this run's weights on this run's port, then restore the user's settings.

    our GGUF tree, so a comparison loads the same weights every backend does
    one server per run: a fixed websocket port would collide with an existing one
    """
    selected = _service(service)
    path = selected.config
    original = path.read_text(encoding="utf-8")
    settings = json.loads(original)
    if not isinstance(settings, dict):
        raise ValueError("Expected a JSON object")
    settings.update({"port": port or selected.port, "extra_models_dir": str(models_dir), "websocket_port": "auto"})
    atomic.write_text(path, json.dumps(settings, indent=2) + "\n")
    try:
        yield
    finally:
        atomic.write_text(path, original)


def _answers(port: int, *, service: speech_cfg.LemonadeStartupServiceSettings | None = None) -> bool:
    try:
        return http_ready(_health_url(port, service=service), timeout=2, strict=True)
    except (requests.HTTPError, requests.RequestException):
        return False


def _ready(
    port: int | None = None,
    timeout_s: float | None = None,
    process: subprocess.Popen[Any] | None = None,
    *,
    service: speech_cfg.LemonadeStartupServiceSettings | None = None,
    listening: Callable[[int], bool] | None = None,
    answering: Callable[[int], bool] | None = None,
) -> bool:
    """Bool form of wait_ready: an adapter asking whether the service can take work."""
    selected = _service(service)
    served = port or selected.port
    budget = timeout_s if timeout_s is not None else selected.startup_timeout_s
    is_listening = launch_util.port_listening if listening is None else listening
    check = (lambda value: _answers(value, service=selected)) if answering is None else answering
    try:
        wait_ready(
            lambda: is_listening(served) and check(served), budget, label="Lemonade", process=process, interval=0.5
        )
        return True
    except TimeoutError:
        return False


def _new_log_path() -> Path:
    return LOG_DIR / f"lemonade_{time.strftime('%Y%m%d-%H%M%S')}.log"


def start(
    models_dir: Path,
    port: int | None = None,
    owned: bool = False,
    *,
    service: speech_cfg.LemonadeStartupServiceSettings | None = None,
    launcher: Callable[..., Any] | None = None,
    readiness: Callable[..., bool] | None = None,
    log_path_maker: Callable[[], Path] | None = None,
) -> tuple[subprocess.Popen[Any], Path]:
    """Start the server on this run's weights. The caller stops it.

    owned: a benchmark covers this server, so it joins the launcher's kill-on-close job and
    cannot outlive the run that started it.
    """
    selected = _service(service)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = _new_log_path() if log_path_maker is None else log_path_maker()
    launch = launch_util.launch_process if launcher is None else launcher
    check = _ready if readiness is None else readiness
    process = launch(
        _server_command(port, service=selected),
        title="Lemonade Server",
        cwd=str(project_cfg.SCRIPTS_DIR),
        report_vram=True,
        log_file=str(log_path),
        bind_job=owned,
    )
    if not check(port, process=process, service=selected):
        launch_util.kill_process_tree(process.pid)
        raise TimeoutError(f"Lemonade Server did not answer {_health_url(port, service=selected)}; see {log_path}")
    return process, log_path


def stop(process: subprocess.Popen[Any], port: int | None = None) -> None:
    launch_util.kill_process_tree(process.pid, ports=port or speech_cfg.LEMONADE_SERVICE.port)


def _health(port: int | None = None) -> dict[str, Any]:
    """The server's own view of what is loaded and whether each wrapped backend is ready."""
    url = f"http://127.0.0.1:{port or speech_cfg.LEMONADE_SERVICE.port}{HEALTH_ROUTE}"
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    value = response.json()
    return value if isinstance(value, dict) else {}


def _loaded(port: int | None = None) -> list[dict[str, Any]]:
    return [row for row in _health(port).get("all_models_loaded") or [] if isinstance(row, dict)]


def load(model: str, port: int | None = None, timeout_s: float | None = None) -> dict[str, Any]:
    """Load one model by name and wait for its backend, instead of stalling inside a first request."""
    served = port or speech_cfg.LEMONADE_SERVICE.port
    requests.post(f"http://127.0.0.1:{served}{LOAD_ROUTE}", json={"model_name": model}, timeout=60).raise_for_status()
    deadline = time.monotonic() + (timeout_s if timeout_s is not None else LOAD_TIMEOUT_S)
    while time.monotonic() < deadline:
        for row in _loaded(served):
            if row.get("backend_health") == "ready" and row.get("model_name") == model:
                return row
        time.sleep(0.5)
    raise TimeoutError(
        f"Lemonade loaded {model} but its backend never reported ready within "
        f"{timeout_s if timeout_s is not None else LOAD_TIMEOUT_S:.0f}s"
    )
