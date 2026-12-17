"""Managed inference endpoints for identical coding-harness tasks."""

import contextlib
import json
import secrets
import socket
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import requests

from scripts.benchmarks.inference_engines.engines import avalon
from scripts.benchmarks.shared import strata as strata_benchmark
from scripts.benchmarks.shared.paths import RunPaths
from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.llamacpp.profiles import LLAMACPP_PROFILES
from scripts.config.shared import contexts
from scripts.config.strata import connections as strata_connections
from scripts.launchers import launch_util
from scripts.launchers.llamacpp import llamacpp
from scripts.launchers.strata import strata_pi
from scripts.shared.http_server import request
from scripts.shared.wait import http_ready, wait_ready


@dataclass
class BenchmarkEndpoint:
    backend: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    context_window: int = contexts.QUICK
    max_tokens: int = 16384
    metadata: dict[str, Any] = field(default_factory=dict)

    def provider(self) -> dict[str, Any]:
        return {
            "baseUrl": self.base_url,
            "api": "openai-completions",
            "apiKey": self.api_key or "noop",
            "models": [
                {
                    "id": self.model,
                    "name": self.model,
                    "reasoning": True,
                    "input": ["text"],
                    "contextWindow": self.context_window,
                    "maxTokens": self.max_tokens,
                    "compat": {"supportsReasoningEffort": False},
                }
            ],
        }


def benchmark_llama_config(
    overrides: dict[str, str], profile: str = "inkling", build: str | None = None
) -> llamacpp.LlamaConfig:
    conf = llamacpp.LlamaConfig(
        profile_name=profile, build_name=build, ini_overrides=overrides, profiles=dict(LLAMACPP_PROFILES)
    )
    conf.profile = replace(conf.profile, extra_args={**conf.profile.extra_args, **overrides})
    return conf


def _port_in_use(port: int) -> bool:
    with socket.socket() as connection:
        connection.settimeout(0.5)
        return connection.connect_ex(("127.0.0.1", port)) == 0


@dataclass(frozen=True)
class _PortControl:
    port_open: Callable[[int], bool] | None = None
    process_ids: Callable[[int], list[int]] | None = None
    stop: Callable[[int], None] | None = None


def _free_ports(ports: int | list[int], label: str, control: _PortControl | None = None) -> None:
    """A benchmark run owns the host: whatever holds its ports is stopped, not reported."""
    selected = _PortControl() if control is None else control
    opened = _port_in_use if selected.port_open is None else selected.port_open
    ids_for = launch_util.listening_process_ids if selected.process_ids is None else selected.process_ids
    terminate = launch_util.kill_processes_on_ports if selected.stop is None else selected.stop
    for port in [ports] if isinstance(ports, int) else ports:
        if opened(port):
            pids = ids_for(port)
            print(f"[INFO] Stopping {label} on port {port}: {', '.join(str(pid) for pid in pids) or 'unknown'}")
            terminate(port)


def preflight(
    conf: llamacpp.LlamaConfig,
    backends: list[str],
    config_path: Path | None = None,
    *,
    control: _PortControl | None = None,
    saved_connections: Callable[[Path | None], list[strata_connections.StrataConnection]] | None = None,
) -> None:
    if "llamacpp" in backends or "avalon" in backends:
        _free_ports(conf.port, "llama.cpp model", control)
    load_connections = strata_connections.saved_connections if saved_connections is None else saved_connections
    try:
        connections = load_connections(config_path)
    except FileNotFoundError:
        if "strata" in backends:
            raise
        connections = []
    _free_ports(
        sorted({coding_clients.STRATA_SERVICE.port, *(item.port for item in connections)}), "Strata backend", control
    )


@contextlib.contextmanager
def _llama_endpoint(conf: llamacpp.LlamaConfig, output: RunPaths) -> Iterator[BenchmarkEndpoint]:
    """the status is reported before the sweep: a server that died on its own is the evidence."""
    _free_ports(conf.port, "llama.cpp server")
    settings = {**conf.get_ini(), **conf.profile.extra_args}
    started = time.perf_counter()
    process = llamacpp.launch(
        conf=conf, mode=base_cfg.ConsoleTerminalLaunchMode.MERGE, log_dir=output.logs / "llamacpp", clear_port=False
    )
    process_started = launch_util.process_start_time(process.pid)
    try:
        status, body, _ = request(f"http://127.0.0.1:{conf.port}/v1/models", timeout=10)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise RuntimeError("Server model list is malformed")
        if status != 200 or conf.alias not in [entry["id"] for entry in payload.get("data", [])]:
            raise RuntimeError("Server model does not match the benchmark model")
        yield BenchmarkEndpoint(
            "llamacpp",
            conf.alias,
            f"http://127.0.0.1:{conf.port}/v1",
            base_cfg.LLAMACPP_API_KEY_NOOP,
            int(settings["ctx-size"]),
            metadata={
                "build": str(conf.build_dir),
                "profile": conf.name,
                "model_file": str(conf.model),
                "settings": settings,
                "reused": False,
                "startup_seconds": time.perf_counter() - started,
                "command": conf.build_cmd(output.logs / "llamacpp-native.log"),
            },
        )
    finally:
        launch_util.stop_process(process, "llama.cpp server")
        launch_util.sweep_escaped_children(conf.port, process_started)


def _strata_config(
    source: strata_connections.StrataConnection, output: RunPaths, conf: llamacpp.LlamaConfig
) -> strata_connections.StrataConnection:
    data = strata_benchmark.runtime_config(source, output.logs / "strata-engine.log", api_key=source.api_key)
    args = list(data["args"])
    context = conf.ini_overrides["ctx-size"]
    if "--max-context" in args:
        args[args.index("--max-context") + 1] = context
    else:
        args += ["--max-context", context]
    data["args"] = args
    data["reasoning_budget_tokens"] = int(conf.ini_overrides["reasoning-budget"])
    if conf.ini_overrides.get("reasoning") == "off":
        data["reasoning_effort"] = "none"
    elif conf.ini_overrides.get("reasoning-effort"):
        data["reasoning_effort"] = conf.ini_overrides["reasoning-effort"]
    path = output.temp / "strata-server.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return strata_connections.StrataConnection(path, data, coding_clients.STRATA_SERVICE.port, source.api_key)


@contextlib.contextmanager
def _strata_endpoint(
    conf: llamacpp.LlamaConfig, output: RunPaths, config_path: Path | None = None
) -> Iterator[BenchmarkEndpoint]:
    """Runtime paths are scoped to this run. Normal Pi/Strata launcher state is not rewritten."""
    connections = strata_connections.saved_connections(config_path)
    _free_ports(sorted({coding_clients.STRATA_SERVICE.port, *(item.port for item in connections)}), "Strata backend")
    source = max(connections, key=lambda item: item.config_path.stat().st_mtime_ns)
    source.api_key = secrets.token_hex(32)
    connection = _strata_config(source, output, conf)
    control = coding_clients.STRATA_SERVICE.control_dir
    command = [
        str(control / "python" / project_cfg.exe_name("python")),
        str(control / "serve" / "server.py"),
        "--engine",
        "strata",
        "--config",
        str(connection.config_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(connection.port),
    ]
    started = time.perf_counter()
    process = launch_util.launch_process(
        command,
        title="Strata benchmark",
        cwd=str(control),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(output.logs / "strata-server.log"),
        env={"STRATA_API_KEY": source.api_key, "PYTHONHOME": None},
    )
    process_started = launch_util.process_start_time(process.pid)
    try:
        model = strata_pi.wait_for_model(connection, process)
        metadata = {
            "source_config": str(source.config_path),
            "model_file": next((value for value in connection.config["args"] if str(value).endswith(".gguf")), None),
            "args": connection.config["args"],
            "startup_seconds": time.perf_counter() - started,
            "reused": False,
            "context_window": int(conf.ini_overrides["ctx-size"]),
            "reasoning_effort": connection.config.get("reasoning_effort"),
            "reasoning_budget": connection.config["reasoning_budget_tokens"],
        }
        yield BenchmarkEndpoint(
            "strata",
            model["id"],
            connection.base_url,
            connection.api_key,
            int(model.get("meta", {}).get("n_ctx") or conf.ini_overrides["ctx-size"]),
            metadata=metadata,
        )
    finally:
        launch_util.stop_process(process, "Strata server")
        launch_util.sweep_escaped_children(connection.port, process_started)


@contextlib.contextmanager
def _avalon_endpoint(conf: llamacpp.LlamaConfig, output: RunPaths) -> Iterator[BenchmarkEndpoint]:

    port = base_cfg.LLAMACPP_SERVICE.port
    _free_ports(port, "llama.cpp/Avalon server")
    for check in (avalon.server_exe(), avalon.model_path(), avalon.mtp_path()):
        if not check.is_file():
            raise RuntimeError(f"Avalon component missing: {check}")
    ctx = str(conf.ini_overrides["ctx-size"])
    argv = avalon.command(output.logs / "avalon-server.log", ctx)
    started = time.perf_counter()
    process = launch_util.launch_process(
        argv,
        "Avalon benchmark",
        cwd=str(avalon.server_exe().parent),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(output.logs / "avalon-server.log"),
        env=avalon.ENV,
    )
    process_started = launch_util.process_start_time(process.pid)
    try:
        wait_ready(
            lambda: http_ready(f"http://127.0.0.1:{port}/health", timeout=2),
            300,
            label="Avalon",
            process=process,
            interval=1,
        )
        listing = requests.get(f"http://127.0.0.1:{port}/v1/models", timeout=10).json()
        if not isinstance(listing, dict):
            raise RuntimeError("Avalon model list is malformed")
        models = listing.get("data", [])
        if avalon.ALIAS not in [entry.get("id") for entry in models]:
            raise RuntimeError("Avalon serves an unexpected model alias")
        yield BenchmarkEndpoint(
            "avalon",
            avalon.ALIAS,
            f"http://127.0.0.1:{port}/v1",
            "",
            int(ctx),
            metadata={
                "model_file": str(avalon.model_path()),
                "mtp_file": str(avalon.mtp_path()),
                "command": argv,
                "startup_seconds": time.perf_counter() - started,
                "reused": False,
            },
        )
    finally:
        launch_util.stop_process(process, "Avalon server")
        launch_util.sweep_escaped_children(port, process_started)


def backend_endpoint(name: str, conf: llamacpp.LlamaConfig, output: RunPaths, config_path: Path | None = None):
    if name == "strata":
        return _strata_endpoint(conf, output, config_path)
    if name == "avalon":
        return _avalon_endpoint(conf, output)
    return _llama_endpoint(conf, output)
