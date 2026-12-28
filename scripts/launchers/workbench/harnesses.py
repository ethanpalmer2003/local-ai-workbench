"""Harness start actions for browser interfaces and console harnesses.

Each browser harness web server binds loopback only. token-gated gateways live in `harness_gateway`.
Pi, Oppi, Goose and Codex have no browser UI and start a console on the PC instead.
"""

import atexit
import base64
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import requests

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.launchers import coding_clients, launch_util
from scripts.launchers.coding_agent import opencode as opencode_launcher
from scripts.launchers.coding_agent import pi_web
from scripts.launchers.strata import strata_pi
from scripts.launchers.workbench.harness_defs import (
    CLI_IDS,
    DEFAULT_HARNESSES,
    NO_WEB_HARNESSES,
    OPENCODE_PORT,
    ROUTES,
    START_ACTIONS,
    WEB_HARNESSES,
    WEB_MANAGED_KEYS,
    HarnessWeb,
)
from scripts.launchers.workbench.harness_gateway import HarnessGateway
from scripts.shared.platform import api as platform_api

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})

_PROCESSES: dict[str, subprocess.Popen[Any]] = {}
_ROUTES: dict[str, str] = {}
_LOCK = threading.RLock()


def _log_path(name: str) -> Path:
    folder = project_cfg.TEMP_ROOT / "workbench"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


def _freehand_environment() -> dict[str, str]:
    home = agent_clients.FREEHAND_CLIENT.home
    root = home.parent
    for folder in (home, root / "appdata", root / "localappdata"):
        folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        {
            "FREEHAND_HOME": str(home),
            "APPDATA": str(root / "appdata"),
            "LOCALAPPDATA": str(root / "localappdata"),
            "PYTHONIOENCODING": "utf-8",
            "PATH": os.pathsep.join(
                [str(project_cfg.VENV_PYTHON.parent), str(project_cfg.TOOL_BIN_DIR), env.get("PATH", "")]
            ),
        }
    )
    return env


def _freehand_state() -> tuple[int, str] | None:
    path = agent_clients.FREEHAND_CLIENT.home / "web.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    url, token = state.get("url"), state.get("token")
    if not isinstance(url, str) or not isinstance(token, str):
        return None
    port = urlsplit(url).port
    return None if port is None else (port, token)


def _freehand_upstream() -> tuple[int, str] | None:
    state = _freehand_state()
    if state is not None and launch_util.port_listening(state[0]):
        return state
    return None


def _freehand_route_name() -> str | None:
    path = agent_clients.FREEHAND_CLIENT.home / "config.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    active = data.get("active_connection") if isinstance(data, dict) else None
    if active == "strata":
        return "local"
    if active == agent_clients.NONLOCAL_CODING_AGENT.provider.provider:
        return "nonlocal"
    return None


def _freehand_config_env(
    provider: agent_clients.NonlocalProviderSettings,
    api_key: str,
    providers: tuple[agent_clients.NonlocalProviderSettings, ...],
) -> dict[str, str]:
    _command, prepared = coding_clients.prepare_freehand(
        provider, api_key=api_key, providers=providers, client=agent_clients.FREEHAND_CLIENT
    )
    env = _freehand_environment()
    env.update(prepared)
    return env


def _shutdown_freehand() -> None:
    state = _freehand_upstream()
    if state is None:
        return
    port, token = state
    response = requests.post(
        f"http://127.0.0.1:{port}/api/shutdown", headers={"Authorization": f"Bearer {token}"}, json={}, timeout=5
    )
    if response.status_code == 409:
        raise RuntimeError("FreeHand is busy; finish the running turn before switching routes.")
    if not response.ok:
        raise RuntimeError(f"FreeHand shutdown returned HTTP {response.status_code}")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not launch_util.port_listening(port):
            return
        time.sleep(0.1)
    raise RuntimeError("FreeHand did not stop")


def _start_freehand(
    provider: agent_clients.NonlocalProviderSettings,
    api_key: str,
    providers: tuple[agent_clients.NonlocalProviderSettings, ...],
) -> None:
    with _LOCK:
        env = _freehand_config_env(provider, api_key, providers)
        if _freehand_upstream() is not None:
            return
        result = subprocess.run(
            [str(agent_clients.FREEHAND_CLIENT.cli), "web", "--background", "--json"],
            cwd=str(project_cfg.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            lines = (result.stderr or result.stdout or "").strip().splitlines()
            raise RuntimeError(f"FreeHand web failed to start: {lines[-1] if lines else 'no output'}")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if _freehand_upstream() is not None:
                return
            time.sleep(0.1)
        raise RuntimeError("FreeHand web started but its loopback address did not answer")


def _opencode_environment(token: str, provider: agent_clients.NonlocalProviderSettings, api_key: str) -> dict[str, str]:
    root = opencode_launcher.ROOT
    for sub in ("config", "data", "state", "cache", "temp", "bin", "localappdata", "desktop/appdata"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    env = opencode_launcher.launch_environment({provider.key_env: api_key})
    env["OPENCODE_SERVER_PASSWORD"] = token
    return env


def _start_opencode(token: str, provider: agent_clients.NonlocalProviderSettings, api_key: str) -> None:
    with _LOCK:
        if launch_util.port_listening(OPENCODE_PORT):
            if not _alive("opencode"):
                raise RuntimeError("OpenCode web is already running outside the workbench; stop it first.")
            _stop_opencode()
        opencode_launcher.write_provider_config(provider)
        exe = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-cli")
        log = _log_path("opencode-web.log")
        with log.open("ab") as stream:
            process = subprocess.Popen(
                [str(exe), "serve", "--hostname", "127.0.0.1", "--port", str(OPENCODE_PORT)],
                cwd=str(project_cfg.BASE_DIR),
                env=_opencode_environment(token, provider, api_key),
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"OpenCode web exited with status {process.returncode}; see {log}")
            if launch_util.port_listening(OPENCODE_PORT):
                _PROCESSES["opencode"] = process
                _ROUTES["opencode"] = "local" if provider.provider == "strata" else "nonlocal"
                return
            time.sleep(0.1)
        launch_util.kill_process_tree(process.pid)
        raise RuntimeError(f"OpenCode web did not listen on 127.0.0.1:{OPENCODE_PORT} in time; see {log}")


def _stop_opencode() -> None:
    with _LOCK:
        process = _PROCESSES.pop("opencode", None)
        _ROUTES.pop("opencode", None)
        if process is None or process.poll() is not None:
            raise ValueError("OpenCode web was not started by the workbench")
        launch_util.kill_process_tree(process.pid)
        process.wait(timeout=10)


def _web_managed(harness_id: str) -> bool:
    return any(_alive(key) for key in WEB_MANAGED_KEYS.get(harness_id, ()))


def _stop_pi_web(harness_id: str) -> None:
    with _LOCK:
        processes = [_PROCESSES.pop(f"{harness_id}-web", None), _PROCESSES.pop(f"{harness_id}-sessiond", None)]
        _ROUTES.pop(harness_id, None)
        if all(process is None for process in processes):
            raise ValueError(f"{harness_id} web was not started by the workbench")
        for process in processes:
            if process is not None and process.poll() is None:
                launch_util.kill_process_tree(process.pid)
                process.wait(timeout=10)


def _spawn_pi_web(harness_id: str, env: dict[str, str], script: str, port: int, label: str) -> subprocess.Popen[Any]:
    log = _log_path(f"pi-web-{harness_id}-{script.removesuffix('.js')}.log")
    with log.open("ab") as stream:
        process = subprocess.Popen(
            pi_web.command(script),
            cwd=str(pi_web.RUNTIME_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + 30
    timed_out = False
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        if launch_util.port_listening(port):
            return process
        time.sleep(0.2)
    else:
        timed_out = True
        launch_util.kill_process_tree(process.pid)
        with contextlib.suppress(Exception):
            process.wait(timeout=5)
    if timed_out:
        raise RuntimeError(f"pi-web {label} for {harness_id} did not listen on 127.0.0.1:{port}; see {log}")
    raise RuntimeError(f"pi-web {label} for {harness_id} exited with status {process.returncode}; see {log}")


def _cleanup_pi_web(started: list[tuple[str, subprocess.Popen[Any]]]) -> None:
    for key, process in started:
        _PROCESSES.pop(key, None)
        if process.poll() is None:
            launch_util.kill_process_tree(process.pid)
            with contextlib.suppress(Exception):
                process.wait(timeout=5)


def _start_pi_web(harness_id: str, provider: agent_clients.NonlocalProviderSettings, api_key: str) -> None:
    with _LOCK:
        if not pi_web.runtime_ready():
            raise RuntimeError("pi-web is not installed under the tools runtime; install it with Bun first")
        env = pi_web.prepare(harness_id, provider, api_key)
        web_port, sessiond_port = pi_web.WEB_PORTS[harness_id], pi_web.SESSIOND_PORTS[harness_id]
        if launch_util.port_listening(web_port) or launch_util.port_listening(sessiond_port):
            if not _web_managed(harness_id):
                raise RuntimeError(f"{harness_id} web is already running outside the workbench; stop it first.")
            _stop_pi_web(harness_id)
        started: list[tuple[str, subprocess.Popen[Any]]] = []
        try:
            for script, port, key, label in (
                ("sessiond.js", sessiond_port, f"{harness_id}-sessiond", "session daemon"),
                ("index.js", web_port, f"{harness_id}-web", "web server"),
            ):
                process = _spawn_pi_web(harness_id, env, script, port, label)
                started.append((key, process))
                _PROCESSES[key] = process
            _ROUTES[harness_id] = "local" if provider.provider == "strata" else "nonlocal"
        except Exception:
            _cleanup_pi_web(started)
            raise


def _ensure_local_provider() -> tuple[agent_clients.NonlocalProviderSettings, str]:
    result = strata_pi.ensure_local_model()
    if result.process is not None:
        _PROCESSES["local-model"] = result.process
    elif not _alive("local-model"):
        _PROCESSES.pop("local-model", None)
    return strata_pi.local_provider(result.connection, result.model), strata_pi.local_api_key(result.connection)


def _alive(harness_id: str) -> bool:
    process = _PROCESSES.get(harness_id)
    return process is not None and process.poll() is None


def _cli_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.update(coding_clients.nonlocal_provider_env())
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _stop_cli(harness_id: str) -> None:
    with _LOCK:
        process = _PROCESSES.pop(harness_id, None)
        _ROUTES.pop(harness_id, None)
        if process is None or process.poll() is not None:
            raise ValueError(f"{harness_id} was not started by the workbench")
        launch_util.kill_process_tree(process.pid)
        process.wait(timeout=10)


def _start_goose_desktop(route: str) -> None:
    with _LOCK:
        if _alive("goose"):
            _stop_cli("goose")
        provider, api_key = _route_provider(route)
        command, env = coding_clients.prepare_goose(
            provider.model,
            provider.base_url,
            api_key,
            headers=provider.goose_headers(),
            context_window=agent_clients.NONLOCAL_CONTEXT_WINDOW if route == "nonlocal" else None,
            client=agent_clients.GOOSE_CLIENT,
            desktop=True,
            nonlocal_route=route == "nonlocal",
        )
        process = subprocess.Popen(command, cwd=str(project_cfg.BASE_DIR), env=env, close_fds=True)
        time.sleep(0.8)
        if process.poll() is not None:
            raise RuntimeError(f"Goose Desktop exited with status {process.returncode}")
        _PROCESSES["goose"] = process
        _ROUTES["goose"] = route


def _start_cli(harness_id: str, route: str) -> None:
    with _LOCK:
        if _alive(harness_id):
            _stop_cli(harness_id)
        module = (
            "scripts.launchers.strata.strata_pi"
            if route == "local"
            else "scripts.launchers.coding_agent.nonlocal_agent"
        )
        flag = "--client" if route == "local" else "--harness"
        process = subprocess.Popen(
            [sys.executable, "-m", module, flag, harness_id],
            cwd=str(project_cfg.BASE_DIR),
            env=_cli_environment(),
            **platform_api.visible_console_options(),
        )
        _PROCESSES[harness_id] = process
        _ROUTES[harness_id] = route


def _stop_owned_at_exit() -> None:
    for process in list(_PROCESSES.values()):
        if process.poll() is None:
            with contextlib.suppress(OSError):
                launch_util.kill_process_tree(process.pid)


atexit.register(_stop_owned_at_exit)


def _route_provider(route: str) -> tuple[agent_clients.NonlocalProviderSettings, str]:
    if route == "local":
        return _ensure_local_provider()
    provider = agent_clients.NONLOCAL_CODING_AGENT.provider
    return provider, provider.api_key()


def _web_running(harness: HarnessWeb) -> bool:
    if harness.id == "freehand":
        return _freehand_upstream() is not None
    return bool(harness.upstream_port and launch_util.port_listening(harness.upstream_port))


def _harness_running(harness_id: str) -> bool:
    if harness_id in CLI_IDS:
        return _alive(harness_id)
    harness = next((item for item in WEB_HARNESSES if item.id == harness_id), None)
    return harness is not None and _web_running(harness)


def _harness_route(harness_id: str) -> str | None:
    if harness_id == "freehand":
        return _freehand_route_name() or _ROUTES.get(harness_id)
    if harness_id == "opencode":
        return opencode_launcher.active_route() or _ROUTES.get(harness_id)
    if harness_id in pi_web.HARNESSES:
        return pi_web.route(harness_id) or _ROUTES.get(harness_id)
    return _ROUTES.get(harness_id)


def _stop_harness(harness_id: str) -> None:
    if harness_id == "freehand":
        _shutdown_freehand()
    elif harness_id == "opencode":
        _stop_opencode()
    elif harness_id in pi_web.HARNESSES:
        _stop_pi_web(harness_id)
    else:
        _stop_cli(harness_id)


def _start_harness(harness_id: str, route: str, token: str) -> None:
    if harness_id == "goose":
        _start_goose_desktop(route)
        return
    if harness_id in CLI_IDS:
        _start_cli(harness_id, route)
        return
    provider, api_key = _route_provider(route)
    if harness_id == "freehand":
        _start_freehand(provider, api_key, tuple(agent_clients.NONLOCAL_PROVIDERS.values()))
    elif harness_id == "opencode":
        _start_opencode(token, provider, api_key)
    else:
        _start_pi_web(harness_id, provider, api_key)


def _restart_harness(harness_id: str, token: str) -> None:
    if not _harness_running(harness_id):
        raise ValueError(f"{harness_id} is not running")
    route = _harness_route(harness_id)
    if route not in ("local", "nonlocal"):
        raise ValueError(f"{harness_id} has no local or nonlocal route to restart")
    _stop_harness(harness_id)
    _start_harness(harness_id, route, token)


def apply_action(harness_id: str, action: str, token: str) -> None:
    """Start a harness with a route, stop or restart it, or stop a running one."""
    if harness_id not in {harness.id for harness in WEB_HARNESSES} | CLI_IDS:
        raise ValueError(f"Unknown harness: {harness_id}")
    if action == "stop":
        _stop_harness(harness_id)
        return
    if action == "restart":
        _restart_harness(harness_id, token)
        return
    if action not in ROUTES:
        raise ValueError("Unknown harness action")
    _start_harness(harness_id, ROUTES[action], token)


def _payload_row(harness: HarnessWeb, token: str) -> dict[str, Any]:
    managed = _web_managed(harness.id)
    running = _web_running(harness)
    route = _harness_route(harness.id) if running else None
    actions = list(START_ACTIONS)
    if running and (harness.id == "freehand" or managed):
        actions.append("stop")
    path = "/?password=" + quote(token, safe="") if harness.id == "opencode" else "/"
    return {
        "id": harness.id,
        "label": harness.label,
        "default_routes": [route for route, harness_id in DEFAULT_HARNESSES.items() if harness_id == harness.id],
        "interface": "Web UI",
        "note": harness.note,
        "browser": True,
        "gateway_port": harness.gateway_port,
        "upstream_port": harness.upstream_port,
        "listening": running,
        "running": running,
        "managed": managed,
        "route": route,
        "actions": actions,
        "path": path,
    }


def payload(bind_host: str, workbench_port: int, token: str, lan_ip: str) -> dict[str, Any]:
    """Every harness, its browser link data and the workbench token used by the gateways."""
    rows = [_payload_row(harness, token) for harness in WEB_HARNESSES]
    for harness_id, label, interface, note in NO_WEB_HARNESSES:
        running = _alive(harness_id)
        actions = [*START_ACTIONS]
        if running:
            actions.append("stop")
        rows.append(
            {
                "id": harness_id,
                "label": label,
                "default_routes": [
                    route for route, default_id in DEFAULT_HARNESSES.items() if default_id == harness_id
                ],
                "interface": interface,
                "note": note,
                "browser": False,
                "listening": running,
                "running": running,
                "managed": running,
                "route": _harness_route(harness_id) if running else None,
                "actions": actions,
            }
        )
    return {
        "bind_host": bind_host,
        "lan_bound": bind_host not in LOOPBACK,
        "lan_ip": lan_ip,
        "workbench_port": workbench_port,
        "defaults": DEFAULT_HARNESSES,
        "harnesses": rows,
    }


def _upstream(harness: HarnessWeb, token: str) -> tuple[int, str] | None:
    if harness.id == "freehand":
        state = _freehand_upstream()
        return None if state is None else (state[0], f"Bearer {state[1]}")
    if harness.id == "opencode":
        if not launch_util.port_listening(OPENCODE_PORT):
            return None
        basic = base64.b64encode(f"opencode:{token}".encode()).decode()
        return OPENCODE_PORT, f"Basic {basic}"
    if harness.upstream_port and launch_util.port_listening(harness.upstream_port):
        return harness.upstream_port, ""
    return None


def start_gateways(host: str, token: Callable[[], str], workbench_port: int) -> HarnessGateway:
    """Start every harness gateway listener and return the handle for shutdown."""
    gateway = HarnessGateway(host, token, workbench_port, upstream=_upstream)
    gateway.start()
    return gateway
