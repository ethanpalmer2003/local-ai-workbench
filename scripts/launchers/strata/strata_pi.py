"""Run Pi against Strata's inference API, reusing an existing model when possible."""

import argparse
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers import launcher_config as cfg
from scripts.launchers.coding_agent import clients as agent_clients
from scripts.launchers.llamacpp.llamacpp_coding import prepare_pi_env
from scripts.launchers.runtime import gpu_selection
from scripts.launchers.runtime.backend_readiness import ready_url
from scripts.launchers.runtime.execution_context import execution_context

LOG_DIR = project_cfg.component("strata").logs_dir


@dataclass
class StrataConnection:
    config_path: Path
    config: dict[str, Any]
    port: int
    api_key: str

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"


LOCAL_API_KEY = "notanapikey"


def _config_entries(file: Path, data: dict[str, Any]) -> list[tuple[Path, dict[str, Any]]]:
    """One connection per entry: a merged file expands to generated per-model files in state."""
    if not isinstance(data.get("models"), dict):
        return [(file, data)]
    shared_value = data.get("shared")
    shared: dict[str, Any] = shared_value if isinstance(shared_value, dict) else {}
    entries = []
    for model_key, entry in data["models"].items():
        if not isinstance(entry, dict):
            continue
        merged: dict[str, Any] = dict(shared)
        merged.update(entry)
        merged.setdefault("api_key", LOCAL_API_KEY)
        generated = project_cfg.component("strata").generated_dir / "profiles" / f"{model_key}.json"
        generated.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(merged, indent=1) + "\n"
        if not generated.is_file() or generated.read_text(encoding="utf-8") != text:
            generated.write_text(text, encoding="utf-8")
        entries.append((generated, merged))
    return entries


def saved_connections(config_path: Path | None = None) -> list[StrataConnection]:
    if config_path is None and agent_clients.STRATA_SERVICE.config_path.is_file():
        config_path = agent_clients.STRATA_SERVICE.config_path
    local_roots = {Path.home() / "AppData" / "Local"}
    if os.environ.get("LOCALAPPDATA"):
        local_roots.add(Path(os.environ["LOCALAPPDATA"]))
    files = (
        [config_path]
        if config_path
        else [
            *sorted((Path.home() / ".strata" / "data" / "native-instances").glob("*.json")),
            *(
                local / "Strata" / "install" / f"strata-{agent_clients.STRATA_SERVICE.model}.json"
                for local in sorted(local_roots)
            ),
        ]
    )
    connections = []
    for file in files:
        if not file.is_file():
            if config_path:
                raise FileNotFoundError(f"Strata configuration not found: {file}")
            continue
        data = paths.load_json(file)
        for entry_path, entry in _config_entries(file, data):
            aliases = entry.get("aliases") or []
            if (
                not config_path
                and agent_clients.STRATA_SERVICE.model not in aliases
                and entry.get("model_name") != agent_clients.STRATA_SERVICE.model_name
            ):
                continue
            entry.setdefault("api_key", LOCAL_API_KEY)
            key = os.environ.get("STRATA_API_KEY") or entry.get("api_key") or LOCAL_API_KEY
            connections.append(
                StrataConnection(entry_path, entry, int(entry.get("port") or agent_clients.STRATA_SERVICE.port), key)
            )
    if not connections:
        raise FileNotFoundError("No saved Strata model configuration. Prepare the model in Strata or pass --config.")
    return connections


def _set_context(args: list[str], context: int) -> None:
    """Set the value beside --max-context, appending the pair when the config omits it."""
    try:
        index = args.index("--max-context")
    except ValueError:
        args.extend(["--max-context", str(context)])
        return
    if index + 1 < len(args):
        args[index + 1] = str(context)
    else:
        args.append(str(context))


def with_context(connection: StrataConnection, context: int, folder: Path | None = None) -> StrataConnection:
    """Materialize the same config with only --max-context changed, never a second hand-edited JSON."""
    if context <= 0:
        raise ValueError("Strata context must be positive")
    args = list(connection.config.get("args") or [])
    _set_context(args, context)
    config = {**connection.config, "args": args}
    for key in ("args_written", "args_derived"):
        values = connection.config.get(key)
        if isinstance(values, list):
            updated = list(values)
            _set_context(updated, context)
            config[key] = updated
    log = config.get("log")
    if isinstance(log, str) and log:
        path = Path(log)
        config["log"] = str(path.with_name(f"{path.stem}-{context}{path.suffix}"))
    target_dir = folder or project_cfg.component("strata").generated_dir / "configs"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{connection.config_path.stem}-{context}.json"
    target.write_text(json.dumps(config, indent=1) + "\n", encoding="utf-8")
    return StrataConnection(target, config, connection.port, connection.api_key)


def ready_model(connection: StrataConnection) -> dict[str, Any] | None:
    headers = {"Authorization": f"Bearer {connection.api_key}"} if connection.api_key else {}
    try:
        response = requests.get(ready_url("strata", connection.port), headers=headers, timeout=3)
    except (requests.ConnectionError, requests.Timeout):
        return None
    if response.status_code == 503:
        return None
    if not response.ok:
        raise RuntimeError(
            f"Strata API on port {connection.port} returned HTTP {response.status_code}; check its API key."
        )
    models = response.json().get("data", [])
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


def running_connection(
    connections: list[StrataConnection], requested: int | None
) -> tuple[StrataConnection | None, dict[str, Any] | None]:
    """The first ready connection and its model, or (None, None) when none is running."""
    for candidate in connections:
        model = ready_model(candidate)
        if model:
            _check_context(model, requested)
            return candidate, model
        if launch_util.backend_running(candidate.port):
            raise RuntimeError(f"Port {candidate.port} is occupied but not ready. Finish loading Strata and retry.")
    return None, None


def prepare_backend(connection: StrataConnection) -> StrataConnection:
    if any(connection.config.get(key) for key in ("mcp_servers", "mcpServers")):
        raise ValueError("Strata config contains MCP servers. Use --config with a backend-only native config.")
    key = os.environ.get("STRATA_API_KEY") or LOCAL_API_KEY
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return StrataConnection(connection.config_path, connection.config, agent_clients.STRATA_SERVICE.port, key)


def start_backend(connection: StrataConnection, log_file: Path | None = None) -> subprocess.Popen[Any]:

    control = agent_clients.STRATA_SERVICE.control_dir
    python = control / "python" / project_cfg.exe_name("python")
    if not python.is_file():
        raise FileNotFoundError(f"Strata's bundled Python was not found: {python}")
    # the config's own engine switches (WMMA, PREFILL_MMQ, ...) reach the engine
    engine_env = {str(key): str(value) for key, value in (connection.config.get("env") or {}).items()}
    if str(connection.config.get("backend", "")).lower() == "hip":
        # the config's `gpu` is an ordinal. Hiding the iGPU makes the discrete card the only HIP device
        engine_env.setdefault("HIP_VISIBLE_DEVICES", str(gpu_selection.rocm_peer_index()))
    target_dir = project_cfg.component("strata").generated_dir / "configs"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{connection.config.get('model_name') or connection.config_path.stem}.json"
    target.write_text(
        json.dumps({**connection.config, "api_key": connection.api_key}, indent=1) + "\n", encoding="utf-8"
    )
    return launch_util.launch_process(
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
        mode=cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(log_file or LOG_DIR / "pi-server.log"),
        env={
            **engine_env,
            "STRATA_API_KEY": connection.api_key,
            "PYTHONHOME": None,
            "PYTHONPATH": None,
            "VIRTUAL_ENV": None,
        },
    )


def wait_for_model(connection: StrataConnection, process: subprocess.Popen[Any]) -> dict[str, Any]:
    deadline = time.monotonic() + agent_clients.STRATA_SERVICE.startup_timeout_s
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Strata exited with code {process.returncode}; see {LOG_DIR / 'pi-server.log'}")
        model = ready_model(connection)
        if model:
            return model
        time.sleep(1)
    raise TimeoutError(f"Strata did not become ready; see {LOG_DIR / 'pi-server.log'}")


def pi_command(connection: StrataConnection, model: dict[str, Any]) -> list[str]:
    path = agent_clients.PI_CLIENT.agent_dir / "models.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    context = int(model.get("meta", {}).get("n_ctx") or contexts.QUICK)
    inputs = model.get("architecture", {}).get("input_modalities", ["text"])
    data.setdefault("providers", {})["strata"] = {
        "baseUrl": connection.base_url,
        "api": "openai-completions",
        "apiKey": "${STRATA_API_KEY}",
        "models": [
            {
                "id": model["id"],
                "name": "Swift 1.5 (Strata)",
                "reasoning": True,
                "input": inputs,
                "contextWindow": context,
                "maxTokens": min(16384, context),
                "compat": {"supportsReasoningEffort": False},
            }
        ],
    }
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return [
        agent_clients.PI_CLIENT.runtime_cmd,
        str(agent_clients.PI_CLIENT.entry),
        *agent_clients.PI_CLIENT.cli_args,
        "--provider",
        "strata",
        "--model",
        model["id"],
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="Saved Strata model configuration (default: discover Swift)")
    parser.add_argument(
        "--context", type=int, help="Override --max-context in the selected config without a second JSON"
    )
    parser.add_argument("--no-start", action="store_true", help="Require an already running Strata backend")
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Pi options after --")
    args = parser.parse_args(argv)

    print("[strata_pi] Execution context: " + json.dumps(execution_context()), flush=True)
    connections = saved_connections(args.config)
    if args.context is not None:
        connections = [with_context(saved, args.context) for saved in connections]
    connection, model = running_connection(connections, args.context)
    if connection is None:
        connection = next(
            (
                saved
                for saved in connections
                if saved.config.get("model_name") == agent_clients.STRATA_SERVICE.model_name
            ),
            None,
        ) or max(connections, key=lambda saved: saved.config_path.stat().st_mtime_ns)
    process = None
    try:
        if model is None:
            if args.no_start:
                raise RuntimeError("Strata is not ready. Load the model in Strata or omit --no-start.")
            if launch_util.backend_running(agent_clients.STRATA_SERVICE.port):
                raise RuntimeError(f"Port {agent_clients.STRATA_SERVICE.port} is occupied; no process was stopped.")
            connection = prepare_backend(connection)
            print(f"[strata_pi] Starting backend; log: {LOG_DIR / 'pi-server.log'}", flush=True)
            process = start_backend(connection)
            model = wait_for_model(connection, process)
        else:
            print(f"[strata_pi] Reusing {connection.base_url}", flush=True)
        env = prepare_pi_env()
        env["STRATA_API_KEY"] = (
            connection.api_key if connection.api_key and connection.api_key.lower() != "none" else "noop"
        )
        client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
        subprocess.run([*pi_command(connection, model), *client_args], cwd=project_cfg.BASE_DIR, env=env, check=True)
    finally:
        if process is not None:
            launch_util.kill_process_tree(process.pid, ports=connection.port)
            process.wait(timeout=15)
            launch_util.report_exit(process, "Strata server")


if __name__ == "__main__":
    main()
