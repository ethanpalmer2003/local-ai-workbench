"""Default local coding backend provider and CLI entry for workbench harnesses."""

import argparse
import contextlib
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
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.launchers import coding_clients, launch_util
from scripts.launchers.llamacpp.llamacpp_coding import prepare_pi_env
from scripts.launchers.strata import strata_pi
from scripts.shared.platform import api as platform_api

FRAMEWORK_PROVIDERS = {"polystrata": "polystrata", "strata": "strata"}
LOCAL_PROVIDER_IDS = frozenset(FRAMEWORK_PROVIDERS.values())


def default_framework() -> str:
    """The default local coding backend, from the framework defaults."""
    return DEFAULT_FRAMEWORKS["llm-coding"]


def default_provider_id() -> str:
    """The provider id the default local coding backend writes into harness configs."""
    return FRAMEWORK_PROVIDERS.get(default_framework(), default_framework())


def is_local_provider_id(provider_id: str | None) -> bool:
    """Whether a harness connection points at a local coding backend."""
    return provider_id in LOCAL_PROVIDER_IDS


@dataclass(frozen=True)
class LocalProvider:
    """A ready local backend provider, its bearer value and any process this call started."""

    provider: agent_clients.NonlocalProviderSettings
    api_key: str
    process: Any = None
    port: int | None = None
    context_window: int | None = None
    input_modalities: tuple[str, ...] = ("text",)


def _model_context(model: dict[str, Any]) -> tuple[int, tuple[str, ...]]:
    raw_meta = model.get("meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    context = int(meta.get("n_ctx") or meta.get("context_length") or contexts.REPO_WORK)
    raw_arch = model.get("architecture")
    arch: dict[str, Any] = raw_arch if isinstance(raw_arch, dict) else {}
    modalities = tuple(str(item) for item in arch.get("input_modalities") or ("text",))
    return context, modalities


def _polystrata_ready_model(port: int, *, getter: Callable[..., Any] | None = None) -> dict[str, Any] | None:
    """The loaded PolyStrata model, or None while the server is absent or loading."""
    get = requests.get if getter is None else getter
    try:
        response = get(f"http://127.0.0.1:{port}/v1/models", timeout=3)
    except (requests.ConnectionError, requests.Timeout):
        return None
    if response.status_code == 503:
        return None
    if not response.ok:
        raise RuntimeError(f"PolyStrata on port {port} returned HTTP {response.status_code}")
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"PolyStrata on port {port} returned a non-object response")
    models = payload.get("data", [])
    return next((item for item in models if isinstance(item, dict) and item.get("id")), None)


def _polystrata_provider(port: int, model: dict[str, Any]) -> agent_clients.NonlocalProviderSettings:
    """OpenAI-compatible provider settings for the PolyStrata model."""
    context, _modalities = _model_context(model)
    return agent_clients.NonlocalProviderSettings(
        provider=FRAMEWORK_PROVIDERS["polystrata"],
        label="Local Qwen4",
        base_url=f"http://127.0.0.1:{port}/v1",
        key_envs=(agent_clients.POLYSTRATA_API_KEY_ENV,),
        model=str(model["id"]),
        model_label=str(model.get("name") or "Qwen4"),
        context_window=context,
    )


def _polystrata_log() -> Path:
    folder = project_cfg.TEMP_ROOT / "workbench"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "polystrata-harness.log"


def _start_polystrata() -> subprocess.Popen[Any]:
    settings = agent_clients.POLYSTRATA_SERVICE
    launcher = project_cfg.BASE_DIR / settings.launcher
    if not launcher.is_file():
        raise FileNotFoundError(f"PolyStrata launcher was not found: {launcher}")
    command = [*platform_api.batch_shell_prefix(), str(launcher)]
    return launch_util.launch_process(
        command,
        title="PolyStrata backend",
        cwd=str(project_cfg.BASE_DIR),
        mode=base_cfg.ConsoleTerminalLaunchMode.MERGE,
        log_file=str(_polystrata_log()),
    )


def _wait_polystrata(port: int, process: subprocess.Popen[Any]) -> dict[str, Any]:
    deadline = time.monotonic() + agent_clients.POLYSTRATA_SERVICE.startup_timeout_s
    log = _polystrata_log()
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"PolyStrata exited with code {process.returncode}; see {log}")
        model = _polystrata_ready_model(port)
        if model:
            return model
        time.sleep(1)
    raise TimeoutError(f"PolyStrata did not become ready; see {log}")


def _ensure_polystrata() -> LocalProvider:
    port = agent_clients.POLYSTRATA_SERVICE.port
    model = _polystrata_ready_model(port)
    if model is not None:
        context, modalities = _model_context(model)
        return LocalProvider(
            _polystrata_provider(port, model), "noop", port=port, context_window=context, input_modalities=modalities
        )
    if launch_util.port_listening(port):
        raise RuntimeError(f"Port {port} is occupied but PolyStrata is not ready.")
    process = _start_polystrata()
    try:
        model = _wait_polystrata(port, process)
    except BaseException:
        with contextlib.suppress(Exception):
            launch_util.kill_process_tree(process.pid, ports=port)
            process.wait(timeout=15)
            launch_util.report_exit(process, "PolyStrata backend")
        raise
    context, modalities = _model_context(model)
    return LocalProvider(
        _polystrata_provider(port, model),
        "noop",
        process=process,
        port=port,
        context_window=context,
        input_modalities=modalities,
    )


def _ensure_strata() -> LocalProvider:
    local = strata_pi.ensure_local_model()
    model = local.model
    context, modalities = _model_context(model)
    return LocalProvider(
        strata_pi.local_provider(local.connection, model),
        strata_pi.local_api_key(local.connection),
        process=local.process,
        port=local.connection.port,
        context_window=context,
        input_modalities=modalities,
    )


def ensure_local_provider() -> LocalProvider:
    """Ensure the default local coding backend is ready and return its harness provider."""
    framework = default_framework()
    if framework == "polystrata":
        return _ensure_polystrata()
    if framework == "strata":
        return _ensure_strata()
    raise RuntimeError(f"Default coding backend {framework!r} has no local harness provider")


def _client_command(local: LocalProvider, client_name: str) -> tuple[list[str], dict[str, str]]:
    provider = local.provider
    if client_name == "pi":
        selected = agent_clients.PI_CLIENT
    elif client_name == "oppi":
        selected = agent_clients.OPPI_CLIENT
    else:
        selected = None
    if selected is not None:
        env = prepare_pi_env(selected)
        env[provider.key_env] = local.api_key
        command = coding_clients.write_pi_provider(
            selected,
            provider.provider,
            provider.base_url,
            provider.key_env,
            provider.model,
            provider.model_label,
            context_window=local.context_window,
            input_modalities=local.input_modalities,
        )
        return command, env
    if client_name == "codex":
        return coding_clients.prepare_codex(
            provider.model,
            provider.base_url,
            provider.key_env,
            api_key=local.api_key,
            provider=provider.provider,
            provider_name=provider.label,
            client=agent_clients.CODEX_CLIENT,
        )
    _command, env = coding_clients.prepare_goose(
        provider.model,
        provider.base_url,
        local.api_key,
        headers=provider.goose_headers(),
        context_window=local.context_window or contexts.REPO_WORK,
        desktop=True,
    )
    return _command, env


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--client",
        choices=("pi", "oppi", "goose", "codex"),
        default=agent_clients.DEFAULT_LOCAL_HARNESS,
        help="Coding harness to run after the default local model is ready.",
    )
    parser.add_argument("client_args", nargs=argparse.REMAINDER, help="Client options after --")
    args = parser.parse_args(argv)
    print("[coding_local] Default coding backend: " + default_framework(), flush=True)
    local = ensure_local_provider()
    try:
        command, env = _client_command(local, args.client)
        client_args = args.client_args[1:] if args.client_args[:1] == ["--"] else args.client_args
        subprocess.run([*command, *client_args], cwd=str(project_cfg.BASE_DIR), env=env, check=True)
    finally:
        if local.process is not None and local.port is not None:
            launch_util.kill_process_tree(local.process.pid, ports=local.port)
            local.process.wait(timeout=15)
            launch_util.report_exit(local.process, "Local coding backend")


if __name__ == "__main__":
    main()
