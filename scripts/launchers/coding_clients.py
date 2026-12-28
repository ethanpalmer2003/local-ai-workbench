import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from scripts.config import launcher_base as base_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.coding_agent import freehand_patch
from scripts.config.coding_agent import mcp as mcp_config
from scripts.config.coding_agent import skills as skills_config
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


def _host_for_url(base_url: str) -> tuple[str, str]:
    parsed = urlsplit(base_url)
    host = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.strip("/")
    if path.endswith("chat/completions"):
        return host, path
    return host, f"{path}/chat/completions" if path else "v1/chat/completions"


def _write_goose_config(home: Path, model: str, servers: dict[str, mcp_config.McpServer]) -> None:
    path = home / "config" / "config.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    data["active_provider"] = "openai"
    providers = data.setdefault("providers", {})
    if not isinstance(providers, dict):
        providers = {}
        data["providers"] = providers
    providers["openai"] = {"enabled": True, "model": model, "configured": True}
    if servers:
        extensions = data.setdefault("extensions", {})
        if not isinstance(extensions, dict):
            extensions = {}
            data["extensions"] = extensions
        for server in servers.values():
            extensions[server.name] = {
                "type": "stdio",
                "name": server.name,
                "enabled": True,
                "cmd": server.command,
                "args": list(server.args),
                "timeout": 60,
                "env_keys": [key for key, _ in server.env],
                "envs": dict(server.env),
            }
    atomic.write_text(path, yaml.safe_dump(data, sort_keys=False))


def _goose_hook_rule(command: str, event: str) -> list[dict[str, Any]]:
    action: dict[str, Any] = {"type": "command", "command": command, "timeout": 30}
    if event == "PreToolUse":
        action["on_failure"] = "block"
    return [{"hooks": [action]}]


def _write_goose_plugin(home: Path, workspace: Path) -> None:
    plugin = home / ".agents" / "plugins" / "project-guards"
    hooks = plugin / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    state_dir = home / project_cfg.GUARD_STATE_RELATIVE
    state_dir.mkdir(parents=True, exist_ok=True)
    command = _guard_command("goose", workspace, state_dir)
    events = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
    manifest = {
        "name": "project-guards",
        "version": "0.1.0",
        "description": "Repository refusal chain and retrieval guard hooks",
    }
    atomic.write_text(plugin / "plugin.json", json.dumps(manifest, indent=2) + "\n")
    atomic.write_text(
        hooks / "hooks.json",
        json.dumps({"hooks": {event: _goose_hook_rule(command, event) for event in events}}, indent=2) + "\n",
    )


def prepare_goose(
    model: str,
    base_url: str,
    api_key: str,
    *,
    headers: dict[str, str] | None = None,
    context_window: int | None = None,
    client: coding_clients.GooseStartupRequestClientSettings | None = None,
    desktop: bool = False,
    nonlocal_route: bool = False,
) -> LaunchResult:
    """State, provider and guard plugin for one goose session against an OpenAI-compatible route."""
    selected = coding_clients.GOOSE_CLIENT if client is None else client
    home = selected.home
    home.mkdir(parents=True, exist_ok=True)
    _write_goose_config(home, model, mcp_config.servers())
    _write_goose_plugin(home, project_cfg.BASE_DIR)
    host, base_path = _host_for_url(base_url)
    custom_headers = {"User-Agent": "goose"}
    if headers:
        custom_headers.update(headers)
    env = _hook_environment(os.environ.copy())
    env.update(
        {
            "GOOSE_PATH_ROOT": str(home),
            "GOOSE_PROVIDER": "openai",
            "GOOSE_MODEL": model,
            "OPENAI_HOST": host,
            "OPENAI_BASE_PATH": base_path,
            "OPENAI_API_KEY": api_key or "noop",
            "OPENAI_CUSTOM_HEADERS": ",".join(f"{name}={value}" for name, value in custom_headers.items()),
            "GOOSE_DISABLE_SESSION_NAMING": "1",
            "GOOSE_MODE": "auto",
            "AGENT": "goose",
        }
    )
    if context_window:
        env["GOOSE_CONTEXT_LIMIT"] = str(context_window)
    if nonlocal_route:
        env["GOOSE_AUTO_COMPACT_THRESHOLD"] = "0.5"
    if desktop:
        desktop_root = home / "desktop"
        for sub in ("roaming", "local", "temp"):
            (desktop_root / sub).mkdir(parents=True, exist_ok=True)
        env.update(
            {
                "APPDATA": str(desktop_root / "roaming"),
                "LOCALAPPDATA": str(desktop_root / "local"),
                "TEMP": str(desktop_root / "temp"),
                "TMP": str(desktop_root / "temp"),
                "TMPDIR": str(desktop_root / "temp"),
            }
        )
        target = selected.desktop_exe
        if not target.is_file():
            raise FileNotFoundError(f"Goose Desktop is not installed at {target}")
        return [str(target)], env
    return [str(selected.exe), "session"], env


def _toml_string(value: str) -> str:
    return json.dumps(value)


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
    command = _guard_command("codex", project_cfg.BASE_DIR, state_dir)
    events = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
    handler = {"type": "command", "command": command, "commandWindows": command, "timeout": 30}
    hooks = {"hooks": {event: [{"hooks": [handler]}] for event in events}}
    atomic.write_text(home / "hooks.json", json.dumps(hooks, indent=2) + "\n")
    env = _hook_environment(os.environ.copy())
    env["CODEX_HOME"] = str(home)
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
    """Compact nonlocal FreeHand routes at half their model window. local routes set no threshold."""
    compaction = data.get("compaction")
    if not isinstance(compaction, dict):
        compaction = {}
    nonlocal_route = provider.provider in coding_clients.NONLOCAL_PROVIDERS
    compaction["enabled"] = nonlocal_route
    if nonlocal_route:
        window = int(provider.context_window or coding_clients.NONLOCAL_CONTEXT_WINDOW)
        compaction["threshold_tokens"] = int(window * coding_clients.NONLOCAL_COMPACTION_FRACTION)
    else:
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
    return {
        "provider": "openai-chat",
        "model": provider.model,
        "api_base": provider.base_url,
        "api_key_env": provider.key_env,
        "auth": "api_key",
    }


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
    for item in providers:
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
    if provider.provider in coding_clients.NONLOCAL_PROVIDERS:
        if provider.context_window:
            data["context_window"] = provider.context_window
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
