"""Run Pi against Strata's inference API, reusing an existing model when possible."""

import argparse
import contextlib
import json
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.config.shared import contexts
from scripts.config.strata import connections as strata_connections
from scripts.launchers import coding_clients, launch_util
from scripts.launchers.llamacpp.llamacpp_coding import prepare_pi_env
from scripts.launchers.runtime import gpu_selection
from scripts.shared.execution_context import execution_context
from scripts.shared.io import atomic
from scripts.shared.processes import ready_url

LOG_DIR = project_cfg.component("strata").logs_dir


def ready_model(
    connection: strata_connections.StrataConnection, *, getter: Callable[..., Any] | None = None
) -> dict[str, Any] | None:
    headers = {"Authorization": f"Bearer {connection.api_key}"} if connection.api_key else {}
    get = requests.get if getter is None else getter
    try:
        response = get(ready_url("strata", connection.port), headers=headers, timeout=3)
    except (requests.ConnectionError, requests.Timeout):
        return None
    if response.status_code == 503:
        return None
    if not response.ok:
        raise RuntimeError(
            f"Strata API on port {connection.port} returned HTTP {response.status_code}; check its API key."
        )
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Strata API on port {connection.port} returned a non-object response")
    models = payload.get("data", [])
    names = {connection.config["model_name"], *(connection.config.get("aliases") or [])}
    model = next((model for model in models if model.get("id") in names), None)
    if model is None:
        raise RuntimeError(f"Port {connection.port} serves a different model; no process was stopped.")
    return model


def _check_context(model: dict[str, Any], requested: int | None) -> None:
    """Refuse to reuse a loaded backend at a different context than the run asked for."""
    if requested is None:
        return
    served = int((model.get("meta") or {}).get("n_ctx") or 0)
    if served and served != requested:
        raise RuntimeError(f"Strata is already serving {served} context; stop it before starting {requested}.")
    if not served:
        print("[WARN] Strata did not report n_ctx; reusing it ignores --context.", flush=True)


def _running_connection(
    connections: list[strata_connections.StrataConnection],
    requested: int | None,
    *,
    ready: Callable[[strata_connections.StrataConnection], dict[str, Any] | None] | None = None,
    backend_running: Callable[[int], bool] | None = None,
) -> tuple[strata_connections.StrataConnection | None, dict[str, Any] | None]:
    """The first ready connection and its model, or (None, None) when none is running."""
    check_ready = ready_model if ready is None else ready
    is_running = launch_util.backend_running if backend_running is None else backend_running
    for candidate in connections:
        model = check_ready(candidate)
        if model:
            _check_context(model, requested)
            return candidate, model
        if is_running(candidate.port):
            raise RuntimeError(f"Port {candidate.port} is occupied but not ready. Finish loading Strata and retry.")
    return None, None


def _prepare_backend(
    connection: strata_connections.StrataConnection, *, log_dir: Path | None = None, api_key: str | None = None
) -> strata_connections.StrataConnection:
    if any(connection.config.get(key) for key in ("mcp_servers", "mcpServers")):
        raise ValueError("Strata config contains MCP servers. Use --config with a backend-only native config.")
    key = strata_connections.api_key_for(connection.config) if api_key is None else api_key
    directory = LOG_DIR if log_dir is None else log_dir
    directory.mkdir(parents=True, exist_ok=True)
    return strata_connections.StrataConnection(
        connection.config_path, connection.config, agent_clients.STRATA_SERVICE.port, key
    )


def start_backend(
    connection: strata_connections.StrataConnection,
    log_file: Path | None = None,
    *,
    executable: Path | None = None,
    launcher: Callable[..., Any] | None = None,
    generated_dir: Path | None = None,
) -> subprocess.Popen[Any]:
    """the config's own engine switches (WMMA, PREFILL_MMQ, ...) reach the engine.

    the config's `gpu` is an ordinal. Hiding the iGPU makes
    the discrete card the only HIP device
    """
    control = agent_clients.STRATA_SERVICE.control_dir
    python = control / "python" / project_cfg.exe_name("python") if executable is None else executable
    if executable is None and not python.is_file():
        raise FileNotFoundError(f"Strata's bundled Python was not found: {python}")
    engine_env = {str(key): str(value) for key, value in (connection.config.get("env") or {}).items()}
    components = project_cfg.component("strata").state_dir / "desktop" / "components"
    if components.is_dir():
        engine_env.setdefault("STRATA_COMPONENTS_DIR", str(components))
    if str(connection.config.get("backend", "")).lower() == "hip":
        engine_env.setdefault("HIP_VISIBLE_DEVICES", str(gpu_selection.rocm_peer_index()))
    target_dir = project_cfg.component("strata").generated_dir / "configs" if generated_dir is None else generated_dir
    target = target_dir / f"{connection.config.get('model_name') or connection.config_path.stem}.json"
    atomic.write_text(target, json.dumps({**connection.config, "api_key": connection.api_key}, indent=1) + "\n")
    launch = launch_util.launch_process if launcher is None else launcher
    return launch(
        [
            str(python),
            str(control / "serve" / "server.py"),
            "--engine",
            "strata",
            "--config",
            str(target),
            "--host",
            "127.0.0.1",
            "--port",
            str(connection.port),
        ],
        title="Strata backend",
        cwd=str(control),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log_file or LOG_DIR / "pi-server.log"),
        env={
            **engine_env,
            "STRATA_API_KEY": connection.api_key,
            "PYTHONHOME": None,
            "PYTHONPATH": None,
            "VIRTUAL_ENV": None,
        },
    )


def wait_for_model(connection: strata_connections.StrataConnection, process: subprocess.Popen[Any]) -> dict[str, Any]:
    deadline = time.monotonic() + agent_clients.STRATA_SERVICE.startup_timeout_s
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Strata exited with code {process.returncode}; see {LOG_DIR / 'pi-server.log'}")
        model = ready_model(connection)
        if model:
            return model
        time.sleep(1)
    raise TimeoutError(f"Strata did not become ready; see {LOG_DIR / 'pi-server.log'}")


def _pi_command(
    connection: strata_connections.StrataConnection,
    model: dict[str, Any],
    *,
    agent_dir: Path | None = None,
    client: agent_clients.SharedStartupRequestCodingClientSettings | None = None,
) -> list[str]:
    selected = agent_clients.PI_CLIENT if client is None else client
    context = int(model.get("meta", {}).get("n_ctx") or contexts.REPO_WORK)
    inputs = tuple(str(item) for item in model.get("architecture", {}).get("input_modalities", ["text"]))
    return coding_clients.write_pi_provider(
        selected,
        "strata",
        connection.base_url,
        "STRATA_API_KEY",
        str(model["id"]),
        "Strata",
        agent_dir=agent_dir,
        context_window=context,
        input_modalities=inputs,
    )


@dataclass(frozen=True)
class LocalModel:
    """A ready local model connection plus the backend process when this call started it."""

    connection: strata_connections.StrataConnection
    model: dict[str, Any]
    process: subprocess.Popen[Any] | None


def local_provider(
    connection: strata_connections.StrataConnection, model: dict[str, Any]
) -> agent_clients.NonlocalProviderSettings:
    """The local Qwen4 route as provider settings for browser-harness configuration."""
    model_id = str(model.get("id") or connection.config.get("model_name") or agent_clients.STRATA_SERVICE.model_name)
    return agent_clients.NonlocalProviderSettings(
        provider="strata",
        label="Local Qwen4",
        base_url=connection.base_url,
        key_envs=("STRATA_API_KEY",),
        model=model_id,
        model_label="Qwen4",
    )


def local_api_key(connection: strata_connections.StrataConnection) -> str:
    """The bearer key a local harness receives. noop when Strata has no key."""
    return connection.api_key if connection.api_key and connection.api_key.lower() != "none" else "noop"


@dataclass(frozen=True)
class MainSeams:
    context: Callable[[], dict[str, Any]] | None = None
    saved: Callable[[Path | None], list[strata_connections.StrataConnection]] | None = None
    ready: Callable[[strata_connections.StrataConnection], dict[str, Any] | None] | None = None
    backend_running: Callable[[int], bool] | None = None
    prepare_backend: Callable[[strata_connections.StrataConnection], strata_connections.StrataConnection] | None = None
    start_backend: Callable[[strata_connections.StrataConnection], subprocess.Popen[Any]] | None = None
    wait_for_model: Callable[[strata_connections.StrataConnection, subprocess.Popen[Any]], dict[str, Any]] | None = None
    prepare_pi_env: Callable[[], dict[str, str]] | None = None
    pi_command: Callable[[strata_connections.StrataConnection, dict[str, Any]], list[str]] | None = None
    client_command: (
        Callable[[str, strata_connections.StrataConnection, dict[str, Any]], tuple[list[str], dict[str, str]]] | None
    ) = None
    run_client: Callable[..., Any] | None = None
    kill: Callable[..., Any] | None = None
    report_exit: Callable[..., Any] | None = None


def ensure_local_model(
    *, config: Path | None = None, context: int | None = None, no_start: bool = False, seams: MainSeams | None = None
) -> LocalModel:
    """Reuse a ready Strata model or start one, returning its connection, model and process."""
    active = MainSeams() if seams is None else seams
    load_connections = strata_connections.saved_connections if active.saved is None else active.saved
    check_running = launch_util.backend_running if active.backend_running is None else active.backend_running
    prepare = _prepare_backend if active.prepare_backend is None else active.prepare_backend
    start = start_backend if active.start_backend is None else active.start_backend
    wait = wait_for_model if active.wait_for_model is None else active.wait_for_model
    connections = load_connections(config)
    if context is not None:
        connections = [strata_connections.with_context(saved, context) for saved in connections]
    connection, model = _running_connection(connections, context, ready=active.ready, backend_running=check_running)
    if connection is not None and model is not None:
        print(f"[strata_pi] Reusing {connection.base_url}", flush=True)
        return LocalModel(connection, model, None)
    chosen = next(
        (saved for saved in connections if saved.config.get("model_name") == agent_clients.STRATA_SERVICE.model_name),
        None,
    ) or max(connections, key=lambda saved: saved.config_path.stat().st_mtime_ns)
    if no_start:
        raise RuntimeError("Strata is not ready. Load the model in Strata or omit --no-start.")
    if check_running(agent_clients.STRATA_SERVICE.port):
        raise RuntimeError(f"Port {agent_clients.STRATA_SERVICE.port} is occupied; no process was stopped.")
    connection = prepare(chosen)
    print(f"[strata_pi] Starting backend; log: {LOG_DIR / 'pi-server.log'}", flush=True)
    process = start(connection)
    try:
        model = wait(connection, process)
    except BaseException:
        kill = launch_util.kill_process_tree if active.kill is None else active.kill
        report_exit = launch_util.report_exit if active.report_exit is None else active.report_exit
        with contextlib.suppress(Exception):
            kill(process.pid, ports=connection.port)
            process.wait(timeout=15)
            report_exit(process, "Strata server")
        raise
    return LocalModel(connection, model, process)


def main(argv: list[str] | None = None, *, seams: MainSeams | None = None) -> None:
    active = MainSeams() if seams is None else seams
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--client",
        choices=("pi", "oppi", "goose", "codex"),
        default=agent_clients.DEFAULT_LOCAL_HARNESS,
        help="Coding harness to run after the Strata model is ready.",
    )
    parser.add_argument(
        "--config", type=Path, help="Saved Strata model configuration (default: tracked Strata profile)"
    )
    parser.add_argument(
        "--context", type=int, help="Override --max-context in the selected config without a second JSON"
    )
    parser.add_argument("--no-start", action="store_true", help="Require an already running Strata backend")
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Client options after --")
    args = parser.parse_args(argv)
    read_context = execution_context if active.context is None else active.context
    pi_env = prepare_pi_env if active.prepare_pi_env is None else active.prepare_pi_env
    command_for = _pi_command if active.pi_command is None else active.pi_command
    run_client = subprocess.run if active.run_client is None else active.run_client
    kill = launch_util.kill_process_tree if active.kill is None else active.kill
    report_exit = launch_util.report_exit if active.report_exit is None else active.report_exit

    print("[strata_pi] Execution context: " + json.dumps(read_context()), flush=True)
    process = None
    connection = None
    try:
        local = ensure_local_model(config=args.config, context=args.context, no_start=args.no_start, seams=active)
        connection, model, process = local.connection, local.model, local.process
        api_key = local_api_key(connection)
        if active.client_command is not None:
            command, env = active.client_command(args.client, connection, model)
        elif args.client == "pi":
            env = pi_env()
            env["STRATA_API_KEY"] = api_key
            command = command_for(connection, model)
        elif args.client == "oppi":
            env = prepare_pi_env(agent_clients.OPPI_CLIENT)
            env["STRATA_API_KEY"] = api_key
            command = _pi_command(connection, model, client=agent_clients.OPPI_CLIENT)
        elif args.client == "codex":
            provider = local_provider(connection, model)
            command, env = coding_clients.prepare_codex(
                provider.model,
                provider.base_url,
                provider.key_env,
                api_key=api_key,
                provider=provider.provider,
                provider_name=provider.label,
                client=agent_clients.CODEX_CLIENT,
            )
        else:
            context_limit = int(model.get("meta", {}).get("n_ctx") or contexts.REPO_WORK)
            command, env = coding_clients.prepare_goose(
                model["id"], connection.base_url, api_key, context_window=context_limit, desktop=True
            )
        client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
        run_client([*command, *client_args], cwd=project_cfg.BASE_DIR, env=env, check=True)
    finally:
        if process is not None and connection is not None:
            kill(process.pid, ports=connection.port)
            process.wait(timeout=15)
            report_exit(process, "Strata server")


if __name__ == "__main__":
    main()
