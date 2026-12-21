import json
import os
from pathlib import Path
from typing import Any

import yaml

from scripts.config import launcher_base as base_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.shared import contexts
from scripts.launchers.llamacpp import llamacpp
from scripts.shared.io import atomic

type LaunchResult = tuple[list[str], dict[str, str]]
type ClientChoice = coding_clients.SharedStartupRequestCodingClientSettings | None


def model_provider(conf: llamacpp.LlamaConfig) -> dict[str, Any]:
    return {
        "baseUrl": f"http://127.0.0.1:{conf.port}/v1",
        "api": "openai-completions",
        "apiKey": base_cfg.LLAMACPP_API_KEY_NOOP,
        "models": [
            {
                "id": conf.alias,
                "name": conf.alias,
                "reasoning": True,
                "compat": {"supportsReasoningEffort": False},
                "input": ["text"],
                "contextWindow": int(
                    {**conf.get_ini(), **conf.profile.extra_args}.get("ctx-size", str(contexts.REPO_WORK))
                ),
                "maxTokens": 16384,
            }
        ],
    }


def _client_setup(
    conf: llamacpp.LlamaConfig,
    provider: dict[str, Any] | None,
    client: coding_clients.SharedStartupRequestCodingClientSettings,
) -> tuple[dict[str, Any], dict[str, str]]:
    client.agent_dir.mkdir(parents=True, exist_ok=True)
    resolved = model_provider(conf) if provider is None else provider
    return resolved, os.environ.copy()


def prepare_ohmypi(
    conf: llamacpp.LlamaConfig,
    provider: dict[str, Any] | None = None,
    provider_name: str = "llamacpp",
    client: ClientChoice = None,
) -> LaunchResult:
    """OMP joins this directory name to homedir, even for an absolute value.

    the compiled native loader uses XDG_DATA_HOME
    independently of PI_CONFIG_DIR
    """
    client = coding_clients.OHMYPI_CLIENT if client is None else client
    provider, env = _client_setup(conf, provider, client)
    models_path = client.agent_dir / "models.yml"
    models = yaml.safe_load(models_path.read_text(encoding="utf-8")) if models_path.exists() else {}
    models.setdefault("providers", {})[provider_name] = provider
    atomic.write_text(models_path, yaml.safe_dump(models, sort_keys=False))
    env["PI_CODING_AGENT_DIR"] = str(client.agent_dir)
    env["PI_CONFIG_DIR"] = os.path.relpath(client.agent_dir.parent, Path.home())
    env["OMP_PROFILE"] = ""
    data_dir = client.agent_dir.parent / "data"
    (data_dir / "omp").mkdir(parents=True, exist_ok=True)
    env["XDG_DATA_HOME"] = str(data_dir)
    env[base_cfg.LLAMACPP_API_KEY_ENV] = base_cfg.LLAMACPP_API_KEY_NOOP
    return [str(client.entry), "--provider", provider_name, "--model", provider["models"][0]["id"]], env


def prepare_nanocoder(
    conf: llamacpp.LlamaConfig,
    provider: dict[str, Any] | None = None,
    provider_name: str = "llamacpp",
    client: ClientChoice = None,
) -> LaunchResult:
    client = coding_clients.NANOCODER_CLIENT if client is None else client
    provider, env = _client_setup(conf, provider, client)
    env["NANOCODER_CONFIG_DIR"] = str(client.agent_dir)
    env["NANOCODER_DATA_DIR"] = str(client.agent_dir / "data")
    env["NANOCODER_LOG_DIR"] = str(client.agent_dir / "logs")
    env["NANOCODER_PROVIDERS"] = json.dumps(
        [
            {
                "name": provider_name,
                "baseUrl": provider["baseUrl"],
                "apiKey": provider["apiKey"],
                "models": [provider["models"][0]["id"]],
                "contextWindow": provider["models"][0]["contextWindow"],
                "maxOutputTokens": provider["models"][0]["maxTokens"],
            }
        ]
    )
    return [
        client.runtime_cmd,
        str(client.entry),
        "--provider",
        provider_name,
        "--model",
        provider["models"][0]["id"],
    ], env
