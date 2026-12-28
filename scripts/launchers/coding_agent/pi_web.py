"""Run pi-web on Bun for the Pi and Oppi harnesses behind workbench gateways.

Pi and Oppi each get their own pi-web data directory and session-daemon TCP port, so the two web
interfaces stay isolated. Oppi uses a seeded web-agent directory with the Oppi extension installed.
"""

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.launchers import coding_clients, coding_local
from scripts.launchers.llamacpp import llamacpp_coding
from scripts.shared.io import atomic

RUNTIME_DIR = project_cfg.TOOL_RUNTIME_DIR / "pi-web"
BUN = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("bun")
PI_SDK_DIR = agent_clients.PI_CLIENT.entry.parents[1]
WEB_PORTS = {"pi": 8504, "oppi": 8505}
SESSIOND_PORTS = {"pi": 8506, "oppi": 8507}
HARNESSES = ("pi", "oppi")


def runtime_ready() -> bool:
    """Whether the Bun-installed pi-web runtime and Bun itself are present."""
    return (
        BUN.is_file()
        and (RUNTIME_DIR / "dist" / "server" / "sessiond.js").is_file()
        and (RUNTIME_DIR / "dist" / "server" / "index.js").is_file()
    )


def command(script: str) -> list[str]:
    """The Bun command for one pi-web server script."""
    return [str(BUN), str(RUNTIME_DIR / "dist" / "server" / script)]


def _client(harness_id: str) -> tuple[agent_clients.SharedStartupRequestCodingClientSettings, Path | None]:
    if harness_id == "pi":
        return agent_clients.PI_CLIENT, None
    if harness_id == "oppi":
        web_agent = agent_clients.OPPI_CLIENT.agent_dir.with_name("web-agent")
        client = replace(
            agent_clients.OPPI_CLIENT,
            agent_dir=web_agent,
            extensions=(*agent_clients.OPPI_CLIENT.extensions, agent_clients.OPPI_EXTENSION),
        )
        return client, agent_clients.PI_CLIENT.agent_dir
    raise ValueError(f"Unknown pi-web harness: {harness_id}")


def _data_dir(harness_id: str) -> Path:
    return project_cfg.component(f"coding_agent/{harness_id}").state_dir / "pi-web" / "data"


def prepare(
    harness_id: str,
    provider: agent_clients.NonlocalProviderSettings,
    api_key: str,
    *,
    client: agent_clients.SharedStartupRequestCodingClientSettings | None = None,
    seed_dir: Path | None = None,
    data_dir: Path | None = None,
) -> dict[str, str]:
    """Write the Pi provider/defaults and return the Bun environment for one pi-web instance."""
    default_client, default_seed = _client(harness_id)
    selected = default_client if client is None else client
    seed = default_seed if seed_dir is None else seed_dir
    env = llamacpp_coding.prepare_pi_env(selected, seed_dir=seed)
    coding_clients.write_pi_provider(
        selected, provider.provider, provider.base_url, provider.key_env, provider.model, provider.model_label
    )
    settings_path = selected.agent_dir / "settings.json"
    settings: dict[str, Any] = {}
    if settings_path.is_file():
        loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("Expected a JSON object")
        settings = loaded
    settings["defaultProvider"] = provider.provider
    settings["defaultModel"] = provider.model
    atomic.write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    target_data = _data_dir(harness_id) if data_dir is None else data_dir
    target_data.mkdir(parents=True, exist_ok=True)
    state_root = target_data.parent
    for sub in ("config", "cache", "state"):
        (state_root / sub).mkdir(parents=True, exist_ok=True)
    for name, value in coding_clients.nonlocal_provider_env().items():
        env.setdefault(name, value)
    env.update(
        {
            provider.key_env: api_key,
            "PI_WEB_PI_PACKAGE_DIR": str(PI_SDK_DIR),
            "PI_CODING_AGENT_DIR": str(selected.agent_dir),
            "PI_WEB_DATA_DIR": str(target_data),
            "PI_WEB_HOST": "127.0.0.1",
            "PI_WEB_PORT": str(WEB_PORTS[harness_id]),
            "PI_WEB_SESSIOND_HOST": "127.0.0.1",
            "PI_WEB_SESSIOND_PORT": str(SESSIOND_PORTS[harness_id]),
            "PI_WEB_SKIP_VERSION_CHECK": "1",
            "PI_WEB_RUNTIME": "bun",
            "XDG_CONFIG_HOME": str(state_root / "config"),
            "XDG_CACHE_HOME": str(state_root / "cache"),
            "XDG_DATA_HOME": str(state_root),
            "XDG_STATE_HOME": str(state_root / "state"),
            "PATH": os.pathsep.join([str(BUN.parent), env.get("PATH", "")]),
        }
    )
    return env


def route(
    harness_id: str, *, client: agent_clients.SharedStartupRequestCodingClientSettings | None = None
) -> str | None:
    """The model route last written to one pi-web harness agent's settings."""
    selected = _client(harness_id)[0] if client is None else client
    path = selected.agent_dir / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    provider = data.get("defaultProvider") if isinstance(data, dict) else None
    if coding_local.is_local_provider_id(provider):
        return "local"
    if provider == agent_clients.NONLOCAL_CODING_AGENT.provider.provider:
        return "nonlocal"
    return None
