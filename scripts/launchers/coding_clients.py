import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.coding_agent import freehand_patch
from scripts.config.coding_agent import mcp as mcp_config
from scripts.config.coding_agent import skills as skills_config
from scripts.config.llamacpp import profiles as llamacpp_profiles
from scripts.config.shared import contexts
from scripts.launchers.llamacpp import llamacpp
from scripts.shared.io import atomic

type LaunchResult = tuple[list[str], dict[str, str]]
type ClientChoice = coding_clients.SharedStartupRequestCodingClientSettings | None


def local_provider_settings() -> tuple[coding_clients.NonlocalProviderSettings, ...]:
    """The two local OpenAI-compatible connections every harness exposes."""
    conf = llamacpp.LlamaConfig()
    context = int({**conf.get_ini(), **conf.profile.extra_args}.get("ctx-size", str(contexts.REPO_WORK)))
    llama_models = tuple(str(entry["id"]) for entry in model_provider(conf)["models"])
    return (
        coding_clients.NonlocalProviderSettings(
            provider=coding_clients.POLYSTRATA_PROVIDER_ID,
            label=coding_clients.POLYSTRATA_LABEL,
            base_url=f"http://127.0.0.1:{coding_clients.POLYSTRATA_SERVICE.port}/v1",
            key_envs=(coding_clients.POLYSTRATA_API_KEY_ENV,),
            model=coding_clients.POLYSTRATA_MODEL_NAME,
            model_label="Qwen4",
            context_window=contexts.REPO_WORK,
            models=(coding_clients.POLYSTRATA_MODEL_NAME,),
        ),
        coding_clients.NonlocalProviderSettings(
            provider=coding_clients.LLAMACPP_PROVIDER_ID,
            label=coding_clients.LLAMACPP_LABEL,
            base_url=f"http://127.0.0.1:{conf.port}/v1",
            key_envs=(base_cfg.LLAMACPP_API_KEY_ENV,),
            model=conf.alias,
            model_label=conf.alias,
            context_window=context,
            models=llama_models,
        ),
    )


def local_provider_env() -> dict[str, str]:
    """No-op bearer values the local PolyStrata and llama.cpp servers accept."""
    return {
        coding_clients.POLYSTRATA_API_KEY_ENV: coding_clients.LOCAL_NOOP_KEY,
        base_cfg.LLAMACPP_API_KEY_ENV: base_cfg.LLAMACPP_API_KEY_NOOP,
    }


def _llama_model_entry(conf: llamacpp.LlamaConfig) -> dict[str, Any]:
    return {
        "id": conf.alias,
        "name": conf.alias,
        "reasoning": True,
        "compat": {"supportsReasoningEffort": False},
        "input": ["text"],
        "contextWindow": int({**conf.get_ini(), **conf.profile.extra_args}.get("ctx-size", str(contexts.REPO_WORK))),
        "maxTokens": 16384,
    }


def model_provider(conf: llamacpp.LlamaConfig, *, api_key: str | None = None) -> dict[str, Any]:
    """Every unique llama.cpp coding model, with the active profile first."""
    configs = [conf]
    configs += [
        llamacpp.LlamaConfig(profile_name=name) for name in llamacpp_profiles.LLAMACPP_PROFILES if name != conf.name
    ]
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in configs:
        if candidate.alias not in seen:
            seen.add(candidate.alias)
            models.append(_llama_model_entry(candidate))
    return {
        "baseUrl": f"http://127.0.0.1:{conf.port}/v1",
        "api": "openai-completions",
        "apiKey": base_cfg.LLAMACPP_API_KEY_NOOP if api_key is None else api_key,
        "models": models,
    }


def _client_setup(
    conf: llamacpp.LlamaConfig,
    provider: dict[str, Any] | None,
    client: coding_clients.SharedStartupRequestCodingClientSettings,
) -> tuple[dict[str, Any], dict[str, str]]:
    client.agent_dir.mkdir(parents=True, exist_ok=True)
    resolved = model_provider(conf) if provider is None else provider
    return resolved, os.environ.copy()


def _read_json_object(path: Path) -> dict[str, Any]:
    """Read a JSON object from *path*, or an empty dict when the file is absent."""
    if not path.is_file():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("Expected a JSON object")
    return loaded


def write_pi_provider(
    client: coding_clients.SharedStartupRequestCodingClientSettings,
    provider: str,
    base_url: str,
    api_key_env: str,
    model_id: str,
    model_label: str,
    *,
    agent_dir: Path | None = None,
    context_window: int | None = None,
    input_modalities: tuple[str, ...] = ("text",),
) -> list[str]:
    """Merge one OpenAI-completions provider into Pi's models.json and return its command."""
    directory = client.agent_dir if agent_dir is None else agent_dir
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "models.json"
    data = _read_json_object(path)
    nonlocal_provider = coding_clients.NONLOCAL_PROVIDERS.get(provider)
    if context_window is not None:
        context = context_window
    elif nonlocal_provider is not None:
        context = int(nonlocal_provider.context_window or coding_clients.NONLOCAL_CONTEXT_WINDOW)
    else:
        context = int(contexts.REPO_WORK)
    data.setdefault("providers", {})[provider] = {
        "baseUrl": base_url,
        "api": "openai-completions",
        "apiKey": f"${{{api_key_env}}}",
        "models": [
            {
                "id": model_id,
                "name": model_label,
                "reasoning": True,
                "input": list(input_modalities),
                "contextWindow": context,
                "maxTokens": min(16384, context),
                "compat": {"supportsReasoningEffort": False},
            }
        ],
    }
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")
    if nonlocal_provider is not None:
        settings_path = directory / "settings.json"
        settings = _read_json_object(settings_path)
        compaction = settings.setdefault("compaction", {})
        if not isinstance(compaction, dict):
            compaction = {}
            settings["compaction"] = compaction
        overrides = compaction.setdefault("modelOverrides", {})
        if not isinstance(overrides, dict):
            overrides = {}
            compaction["modelOverrides"] = overrides
        key = f"{provider}/{model_id}"
        override = overrides.setdefault(key, {})
        if not isinstance(override, dict):
            override = {}
            overrides[key] = override
        override["reserveTokens"] = context - int(context * coding_clients.NONLOCAL_COMPACTION_FRACTION)
        atomic.write_text(settings_path, json.dumps(settings, indent=2) + "\n")
    return [client.runtime_cmd, str(client.entry), *client.cli_args, "--provider", provider, "--model", model_id]


def write_pi_local_providers(client: coding_clients.SharedStartupRequestCodingClientSettings) -> None:
    """Merge both local connections into Pi's models.json without changing the active route."""
    polystrata, llamacpp_provider = local_provider_settings()
    write_pi_provider(
        client,
        polystrata.provider,
        polystrata.base_url,
        polystrata.key_env,
        polystrata.model,
        polystrata.model_label,
        context_window=polystrata.context_window,
    )
    path = client.agent_dir / "models.json"
    data = _read_json_object(path)
    data.setdefault("providers", {})[llamacpp_provider.provider] = model_provider(
        llamacpp.LlamaConfig(), api_key=f"${{{llamacpp_provider.key_env}}}"
    )
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")


def write_pi_mcp(directory: Path) -> Path:
    """Merge the shared MCP servers into one Pi agent directory's mcp.json."""
    path = directory / "mcp.json"
    data = _read_json_object(path)
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    for name, server in mcp_config.servers().items():
        servers[name] = server.as_dict()
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


def _runtime_for_hooks() -> str:
    """The Bun runtime Pi already uses, so guard hooks do not depend on Node."""
    return coding_clients.PI_CLIENT.runtime_cmd


def _command_text(parts: list[str]) -> str:
    """Join command arguments, quoting only ones that contain whitespace.

    Codex on Windows passes the hook command through a shell that does not accept a quoted
    executable path, so a path without spaces must stay bare.
    """
    return " ".join(
        part if part and not any(char.isspace() for char in part) else '"' + part.replace('"', '\\"') + '"'
        for part in parts
    )


def _guard_command(host: str, workspace: Path, state_dir: Path) -> str:
    script = project_cfg.EVENT_GUARD
    return _command_text(
        [
            Path(_runtime_for_hooks()).as_posix(),
            script.as_posix(),
            "--host",
            host,
            "--workspace",
            workspace.as_posix(),
            "--state-dir",
            state_dir.as_posix(),
            "--retrieval-visible",
            "true" if mcp_config.servers() else "false",
        ]
    )


def _hook_environment(env: dict[str, str]) -> dict[str, str]:
    base_cfg.LAUNCH.temp_dir.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(base_cfg.LAUNCH.temp_dir)
    extra = os.pathsep.join(
        part for part in (str(project_cfg.VENV_PYTHON.parent), str(project_cfg.TOOL_BIN_DIR)) if part
    )
    env["PATH"] = extra + os.pathsep + env.get("PATH", "")
    env["AI_PROJECT_ROOT"] = str(project_cfg.BASE_DIR)
    return env


def _toml_string(value: str) -> str:
    return json.dumps(value)


def _codex_local_profiles(item: coding_clients.NonlocalProviderSettings) -> list[tuple[str, str]]:
    """Profile file names and models for one local Codex connection."""
    if item.provider != coding_clients.LLAMACPP_PROVIDER_ID:
        return [(item.provider, item.model)]
    default = llamacpp.LlamaConfig().alias
    profiles: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name in llamacpp_profiles.LLAMACPP_PROFILES:
        conf = llamacpp.LlamaConfig(profile_name=name)
        if conf.alias in seen:
            continue
        seen.add(conf.alias)
        profiles.append(("llamacpp" if conf.alias == default else name, conf.alias))
    return profiles


def prepare_codex(
    model: str,
    base_url: str,
    api_key_env: str,
    *,
    api_key: str | None = None,
    provider: str | None = None,
    provider_name: str | None = None,
    client: coding_clients.CodexStartupRequestClientSettings | None = None,
) -> LaunchResult:
    """Isolated CODEX_HOME with the provider config and lifecycle guard hooks."""
    route = coding_clients.NONLOCAL_CODING_AGENT.provider
    provider = route.provider if provider is None else provider
    provider_name = route.label if provider_name is None else provider_name
    selected = coding_clients.CODEX_CLIENT if client is None else client
    home = selected.home
    home.mkdir(parents=True, exist_ok=True)
    state_dir = home / project_cfg.GUARD_STATE_RELATIVE
    state_dir.mkdir(parents=True, exist_ok=True)
    config_lines = [f"model = {_toml_string(model)}", f"model_provider = {_toml_string(provider)}"]
    if provider in coding_clients.NONLOCAL_PROVIDERS:
        config_lines += [
            f"model_context_window = {coding_clients.NONLOCAL_CONTEXT_WINDOW}",
            f"model_auto_compact_token_limit = {coding_clients.NONLOCAL_COMPACTION_LIMIT}",
        ]
    config_lines += [
        "",
        f"[model_providers.{provider}]",
        f"name = {_toml_string(provider_name)}",
        f"base_url = {_toml_string(base_url)}",
        f"env_key = {_toml_string(api_key_env)}",
        'wire_api = "responses"',
    ]
    locals_to_add = [item for item in local_provider_settings() if item.provider != provider]
    for item in locals_to_add:
        config_lines += [
            "",
            f"[model_providers.{item.provider}]",
            f"name = {_toml_string(item.label)}",
            f"base_url = {_toml_string(item.base_url)}",
            f"env_key = {_toml_string(item.key_env)}",
            'wire_api = "responses"',
        ]
    for server in mcp_config.servers().values():
        args = ", ".join(_toml_string(item) for item in server.args)
        config_lines += [
            "",
            f"[mcp_servers.{server.name}]",
            f"command = {_toml_string(server.command)}",
            f"args = [{args}]",
        ]
        if server.env:
            config_lines += ["", f"[mcp_servers.{server.name}.env]"]
            config_lines += [f"{key} = {_toml_string(value)}" for key, value in server.env]
    atomic.write_text(home / "config.toml", "\n".join(config_lines) + "\n")
    for item in local_provider_settings():
        profiles = _codex_local_profiles(item)
        for profile_name, model in profiles:
            profile_lines = [f"model = {_toml_string(model)}", f"model_provider = {_toml_string(item.provider)}"]
            if item.context_window:
                profile_lines.append(f"model_context_window = {item.context_window}")
            atomic.write_text(home / f"{profile_name}.config.toml", "\n".join(profile_lines) + "\n")
    command = _guard_command("codex", project_cfg.BASE_DIR, state_dir)
    events = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
    handler = {"type": "command", "command": command, "commandWindows": command, "timeout": 30}
    hooks = {"hooks": {event: [{"hooks": [handler]}] for event in events}}
    atomic.write_text(home / "hooks.json", json.dumps(hooks, indent=2) + "\n")
    env = _hook_environment(os.environ.copy())
    env["CODEX_HOME"] = str(home)
    env.update(local_provider_env())
    if api_key:
        env[api_key_env] = api_key
    return [str(selected.exe)], env


def _freehand_guard_command() -> str:
    runtime = Path(_runtime_for_hooks()).as_posix()
    script = project_cfg.FREEHAND_GUARD.as_posix()
    return _command_text([runtime, script])


def _write_freehand_mcp(data: dict[str, Any]) -> None:
    existing = data.get("mcp_servers")
    servers = dict(existing) if isinstance(existing, dict) else {}
    for name, server in mcp_config.servers().items():
        entry: dict[str, Any] = {"command": server.command, "args": list(server.args)}
        if server.cwd:
            entry["cwd"] = server.cwd
        if server.env:
            entry["env"] = dict(server.env)
        servers[name] = entry
    data["mcp_servers"] = servers


def _write_freehand_compaction(data: dict[str, Any], provider: coding_clients.NonlocalProviderSettings) -> None:
    """Compact nonlocal routes at half their model window. Local routes compact only at the window edge."""
    compaction = data.get("compaction")
    if not isinstance(compaction, dict):
        compaction = {}
    if provider.context_window:
        compaction["enabled"] = True
        if provider.provider in coding_clients.NONLOCAL_PROVIDERS:
            window = int(provider.context_window)
            compaction["threshold_tokens"] = int(window * coding_clients.NONLOCAL_COMPACTION_FRACTION)
        else:
            compaction.pop("threshold_tokens", None)
    else:
        compaction["enabled"] = False
        compaction.pop("threshold_tokens", None)
    data["compaction"] = compaction


def _write_freehand_hook_event(hooks: dict[str, Any], event: str, command: str) -> None:
    current = hooks.get(event)
    if isinstance(current, dict):
        current = [current]
    elif not isinstance(current, list):
        current = []
    kept = [
        item
        for item in current
        if not (
            isinstance(item, dict)
            and isinstance(item.get("command"), str)
            and "harness/guards/freehand_guard.mjs" in item["command"].replace("\\", "/")
        )
    ]
    hooks[event] = [*kept, {"command": command, "timeout_s": 15}]


def _write_freehand_hooks(data: dict[str, Any]) -> None:
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
        data["hooks"] = hooks
    command = _freehand_guard_command()
    _write_freehand_hook_event(hooks, "pre_bash", command)
    _write_freehand_hook_event(hooks, "prompt", command)


def _freehand_route(provider: coding_clients.NonlocalProviderSettings) -> dict[str, Any]:
    route: dict[str, Any] = {
        "provider": "openai-chat",
        "model": provider.model,
        "api_base": provider.base_url,
        "api_key_env": provider.key_env,
        "auth": "api_key",
    }
    if provider.context_window:
        route["context_window"] = int(provider.context_window)
    return route


def _freehand_connection(
    connections: dict[str, Any], provider: coding_clients.NonlocalProviderSettings
) -> tuple[str, dict[str, Any]]:
    route = _freehand_route(provider)
    matched = next(
        (
            cid
            for cid, profile in connections.items()
            if isinstance(profile, dict)
            and isinstance(profile.get("config"), dict)
            and profile["config"].get("provider") == route["provider"]
            and str(profile["config"].get("api_base") or "").rstrip("/") == provider.base_url.rstrip("/")
            and profile["config"].get("api_key_env") == provider.key_env
            and (profile["config"].get("auth") or "auto") == route["auth"]
        ),
        None,
    )
    if matched is not None:
        cid = matched
    else:
        cid = provider.provider
        suffix = 2
        while cid in connections:
            cid = f"{provider.provider}-{suffix}"
            suffix += 1
    stored = connections.get(cid)
    profile = stored if isinstance(stored, dict) else {}
    stored_config = profile.get("config")
    existing_config = stored_config if isinstance(stored_config, dict) else {}
    updated = dict(profile)
    updated["name"] = provider.label
    updated["config"] = {**existing_config, **route}
    if provider.models:
        updated["models"] = list(provider.models)
    connections[cid] = updated
    return cid, route


def _freehand_connections(data: dict[str, Any]) -> dict[str, Any]:
    connections = data.get("connections")
    if not isinstance(connections, dict):
        connections = {}
        data["connections"] = connections
    return connections


def _freehand_active_config(connections: dict[str, Any], data: dict[str, Any]) -> None:
    active = data.get("active_connection")
    if not isinstance(active, str) or not isinstance(connections.get(active), dict):
        return
    profile = connections[active]
    config = profile.get("config")
    if not isinstance(config, dict):
        config = {}
        profile["config"] = config
    for key in ("provider", "model", "api_base", "api_key_env", "auth"):
        if key in data:
            config[key] = data[key]


def _freehand_projects(data: dict[str, Any]) -> None:
    policy = data.get("shell_environment_policy")
    if isinstance(policy, dict):
        policy.setdefault("ignore_default_excludes", False)
    else:
        data["shell_environment_policy"] = {"ignore_default_excludes": False}
    projects = data.get("projects")
    if not isinstance(projects, dict):
        projects = {}
        data["projects"] = projects
    projects[str(project_cfg.BASE_DIR.resolve())] = "trusted"


def write_freehand_config(
    provider: coding_clients.NonlocalProviderSettings,
    *,
    providers: Iterable[coding_clients.NonlocalProviderSettings] = (),
    client: coding_clients.FreehandStartupRequestClientSettings | None = None,
) -> Path:
    """Write FreeHand's isolated config with the nonlocal routes, trusted folder and pre-bash guard hook."""
    selected = coding_clients.FREEHAND_CLIENT if client is None else client
    selected.home.mkdir(parents=True, exist_ok=True)
    path = selected.home / "config.json"
    data = _read_json_object(path)
    connections = _freehand_connections(data)
    _freehand_active_config(connections, data)
    ordered: list[coding_clients.NonlocalProviderSettings] = [provider]
    for item in (*providers, *local_provider_settings()):
        if all(existing.provider != item.provider for existing in ordered):
            ordered.append(item)
    active_cid = ""
    active_route: dict[str, Any] = {}
    for item in ordered:
        cid, route = _freehand_connection(connections, item)
        if item.provider == provider.provider:
            active_cid, active_route = cid, route
    data["active_connection"] = active_cid
    data.update(active_route)
    _freehand_projects(data)
    _write_freehand_mcp(data)
    _write_freehand_compaction(data, provider)
    if provider.context_window:
        data["context_window"] = int(provider.context_window)
    else:
        data.pop("context_window", None)
    _write_freehand_hooks(data)
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


def _write_freehand_keys(
    home: Path,
    provider: coding_clients.NonlocalProviderSettings,
    providers: Iterable[coding_clients.NonlocalProviderSettings],
    api_key: str | None,
) -> None:
    path = home / "auth.json"
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(loaded, dict):
            return
        data = loaded
    keys = data.get("api_keys")
    if not isinstance(keys, dict):
        keys = {}
        data["api_keys"] = keys
    data.setdefault("active", None)
    data.setdefault("accounts", {})
    active_key = api_key or provider.available_key()
    if active_key:
        keys[provider.key_env] = active_key
    for item in tuple(providers):
        if item.provider == provider.provider:
            continue
        value = item.available_key()
        if value:
            keys[item.key_env] = value
    for name, value in local_provider_env().items():
        keys.setdefault(name, value)
    atomic.write_text(path, json.dumps(data, indent=1) + "\n")


def prepare_freehand(
    provider: coding_clients.NonlocalProviderSettings,
    *,
    api_key: str | None = None,
    providers: Iterable[coding_clients.NonlocalProviderSettings] = (),
    client: coding_clients.FreehandStartupRequestClientSettings | None = None,
) -> LaunchResult:
    """Isolated FREEHAND_HOME with provider config and pre-bash guard hook, plus app launch environment."""
    selected = coding_clients.FREEHAND_CLIENT if client is None else client
    provider_list = tuple(providers)
    write_freehand_config(provider, providers=provider_list, client=selected)
    _write_freehand_keys(selected.home, provider, provider_list, api_key)
    freehand_patch.ensure_web_resume(selected.framework_dir)
    freehand_patch.ensure_prompt_hook(selected.framework_dir)
    skills_config.sync(selected.home / "skills")
    root = selected.home.parent
    for folder in (root / "appdata", root / "localappdata", selected.home / project_cfg.GUARD_STATE_RELATIVE):
        folder.mkdir(parents=True, exist_ok=True)
    env = _hook_environment(os.environ.copy())
    env.update(
        {
            "FREEHAND_HOME": str(selected.home),
            "APPDATA": str(root / "appdata"),
            "LOCALAPPDATA": str(root / "localappdata"),
        }
    )
    env.update(local_provider_env())
    for item in (provider, *provider_list):
        if item.provider == provider.provider:
            continue
        key = item.available_key()
        if key:
            env[item.key_env] = key
    if api_key:
        env[provider.key_env] = api_key
    return [str(selected.exe)], env


def nonlocal_provider_env() -> dict[str, str]:
    """Every nonlocal provider key available in the environment, under its canonical name."""
    env: dict[str, str] = {}
    for provider in coding_clients.NONLOCAL_PROVIDERS.values():
        key = provider.available_key()
        if key:
            env[provider.key_env] = key
    return env
