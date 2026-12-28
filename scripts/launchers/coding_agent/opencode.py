"""Launch OpenCode Desktop with its state rooted under C:\\AI."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.config.coding_agent import mcp as mcp_config
from scripts.config.coding_agent import skills as skills_config
from scripts.launchers import coding_clients, coding_local, launch_util
from scripts.shared.io import atomic

ROOT = project_cfg.OPENCODE_RUNTIME_DIR
TOOLS = project_cfg.TOOL_RUNTIME_DIR
BUILTIN_PROVIDERS = {"openrouter", "opencode-go"}


def _opencode_executable(local_app_data: Path | None = None) -> Path:
    """The managed catalog install when present, otherwise the legacy per-user app."""
    managed = project_cfg.component("coding_agent/opencode").framework_dir / project_cfg.exe_name("opencode-desktop")
    if managed.is_file():
        return managed
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    root = local if local_app_data is None else local_app_data
    return root / "Programs" / "ai.opencode.desktop" / project_cfg.exe_name("opencode-desktop")


JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', re.DOTALL)
JSONC_TEXT = re.compile(r'"(?:\\.|[^"\\])*"|[^"]+')
TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def _strip_jsonc(text: str) -> str:
    """Drop JSONC comments and trailing commas outside string literals."""
    without_comments = JSONC_TOKEN.sub(lambda match: match.group(0) if match.group(0).startswith('"') else "", text)
    return JSONC_TEXT.sub(
        lambda match: match.group(0) if match.group(0).startswith('"') else TRAILING_COMMA.sub(r"\1", match.group(0)),
        without_comments,
    )


def write_provider_config(
    active: agent_settings.NonlocalProviderSettings | None = None, *, root: Path | None = None
) -> Path:
    """Merge custom providers and the chosen default model into OpenCode's config."""
    base = ROOT if root is None else root
    path = base / "config" / "opencode" / "opencode.jsonc"
    chosen = agent_settings.NONLOCAL_CODING_AGENT.provider if active is None else active
    data: dict[str, object] = {}
    if path.is_file():
        loaded = json.loads(_strip_jsonc(path.read_text(encoding="utf-8")))
        if not isinstance(loaded, dict):
            raise ValueError("Expected an OpenCode config JSON object")
        data = loaded
    providers = data.get("provider")
    if not isinstance(providers, dict):
        providers = {}
        data["provider"] = providers
    entries = dict(agent_settings.NONLOCAL_PROVIDERS)
    entries.setdefault(chosen.provider, chosen)
    for provider in entries.values():
        if provider.provider in BUILTIN_PROVIDERS:
            continue
        model_entry: dict[str, object] = {"name": provider.model_label}
        if provider.context_window:
            model_entry["limit"] = {"context": provider.context_window, "output": 16384}
        providers[provider.provider] = {
            "npm": "@ai-sdk/openai-compatible",
            "name": provider.label,
            "env": list(provider.key_envs),
            "options": {"baseURL": provider.base_url, "apiKey": f"{{env:{provider.key_env}}}"},
            "models": {provider.model: model_entry},
        }
    data["model"] = f"{chosen.provider}/{chosen.model}"
    _write_mcp_config(data, base)
    if chosen.provider in agent_settings.NONLOCAL_PROVIDERS:
        data["compaction"] = {"buffer": "50%"}
    else:
        data.pop("compaction", None)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


def _write_mcp_config(data: dict[str, object], base: Path) -> None:
    """Merge the shared MCP servers and flattened skills into an OpenCode config."""
    mcp = data.get("mcp")
    if not isinstance(mcp, dict):
        mcp = {}
        data["mcp"] = mcp
    servers = mcp.get("servers")
    if not isinstance(servers, dict):
        servers = {}
        mcp["servers"] = servers
    for name, server in mcp_config.servers().items():
        entry: dict[str, object] = {"type": "local", "command": [server.command, *server.args]}
        if server.cwd:
            entry["cwd"] = server.cwd
        if server.env:
            entry["environment"] = dict(server.env)
        servers[name] = entry
    data.setdefault(
        "instructions",
        [
            project_cfg.AGENTS_INSTRUCTIONS.as_posix(),
            project_cfg.AGENTS_RULES_DIR.as_posix() + "/*.md",
            (project_cfg.AGENTS_RULES_DIR / "windows").as_posix() + "/*.md",
        ],
    )
    data.setdefault("permissions", [{"action": "external_directory", "resource": "*", "effect": "deny"}])
    skills_config.sync(base / "config" / "opencode" / "skills")


def active_route(root: Path | None = None) -> str | None:
    """The local or nonlocal route saved as OpenCode's active model, or None when unknown."""
    base = ROOT if root is None else root
    path = base / "config" / "opencode" / "opencode.jsonc"
    try:
        data = json.loads(_strip_jsonc(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    model = data.get("model") if isinstance(data, dict) else None
    if not isinstance(model, str):
        return None
    provider = model.split("/", 1)[0]
    if coding_local.is_local_provider_id(provider):
        return "local"
    if provider == agent_settings.NONLOCAL_CODING_AGENT.provider.provider:
        return "nonlocal"
    return None


def launch_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The OpenCode environment, keeping app state separate from shared tooling and model data."""
    env = os.environ.copy()
    env.update(coding_clients.nonlocal_provider_env())
    if extra:
        env.update(extra)
    env.update(
        {
            "XDG_CONFIG_HOME": str(ROOT / "config"),
            "XDG_DATA_HOME": str(ROOT / "data"),
            "XDG_STATE_HOME": str(ROOT / "state"),
            "XDG_CACHE_HOME": str(ROOT / "cache"),
            "APPDATA": str(ROOT / "desktop" / "appdata"),
            "LOCALAPPDATA": str(ROOT / "localappdata"),
            "UV_CACHE_DIR": str(project_cfg.TOOL_UV_DIR / "cache"),
            "UV_PYTHON_INSTALL_DIR": str(project_cfg.TOOL_UV_DIR / "python"),
            "UV_TOOL_DIR": str(project_cfg.TOOL_UV_TOOLS_DIR),
            "UV_TOOL_BIN_DIR": str(project_cfg.TOOL_BIN_DIR),
            "BUN_INSTALL": str(project_cfg.TOOL_BUN_DIR),
            "BUN_INSTALL_CACHE_DIR": str(project_cfg.TOOL_BUN_CACHE_DIR),
            "BUN_RUNTIME_TRANSPILER_CACHE_PATH": str(project_cfg.TOOL_BUN_TRANSPILER_DIR),
            "PATH": os.pathsep.join((str(project_cfg.TOOL_BIN_DIR), str(ROOT / "bin"), env.get("PATH", ""))),
            "TEMP": str(ROOT / "temp"),
            "TMP": str(ROOT / "temp"),
            "TMPDIR": str(ROOT / "temp"),
        }
    )
    return env


def main(argv: list[str] | None = None, *, extra_env: dict[str, str] | None = None) -> int:
    """Create the workspace folders and start OpenCode Desktop with its rooted environment."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    for folder in (
        ROOT / "config",
        ROOT / "data",
        ROOT / "state",
        ROOT / "cache",
        ROOT / "temp",
        ROOT / "localappdata",
        project_cfg.TOOL_UV_DIR / "cache",
        project_cfg.TOOL_UV_DIR / "python",
        project_cfg.TOOL_UV_TOOLS_DIR,
        project_cfg.TOOL_BUN_CACHE_DIR,
        project_cfg.TOOL_BUN_TRANSPILER_DIR,
        project_cfg.QMD_MODELS_DIR,
    ):
        folder.mkdir(parents=True, exist_ok=True)
    write_provider_config()
    exe = _opencode_executable()
    if not exe.is_file():
        launch_util.show_error(f"OpenCode executable not found: {exe}", "OpenCode launcher")
        return 1
    subprocess.Popen([str(exe)], cwd=str(exe.parent), env=launch_environment(extra_env), close_fds=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
