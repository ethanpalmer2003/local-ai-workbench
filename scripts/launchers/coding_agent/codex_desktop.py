"""Configure and open the installed Codex Desktop app for one repository route."""

import json
import re
import subprocess
from pathlib import Path

import psutil

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_clients
from scripts.shared.io import atomic

PROVIDER_IDS = {"local": "repo_local", "nonlocal": "repo_nonlocal"}


def _client(
    client: agent_clients.CodexStartupRequestClientSettings | None,
) -> agent_clients.CodexStartupRequestClientSettings:
    return agent_clients.CODEX_CLIENT if client is None else client


def _config_path(client: agent_clients.CodexStartupRequestClientSettings | None = None) -> Path:
    """The user-level Codex config file Codex Desktop reads."""
    return _client(client).desktop_home / "config.toml"


def _without_section(lines: list[str], header: str) -> list[str]:
    kept: list[str] = []
    skipping = False
    for line in lines:
        if line.lstrip().startswith("[") and line.strip().endswith("]"):
            skipping = line.strip() == header
        if not skipping:
            kept.append(line)
    return kept


def _set_root(lines: list[str], key: str, value: str) -> None:
    first = next((index for index, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
    pattern = re.compile(rf"^{re.escape(key)}\s*=")
    replacement = f"{key} = {json.dumps(value)}"
    for index in range(first):
        if pattern.match(lines[index]):
            lines[index] = replacement
            return
    lines.insert(first, replacement)


def configure(
    route: str,
    provider: agent_clients.NonlocalProviderSettings,
    *,
    model: str | None = None,
    client: agent_clients.CodexStartupRequestClientSettings | None = None,
) -> Path:
    """Merge the active provider and model into Codex Desktop's user config.toml."""
    if route not in PROVIDER_IDS:
        raise ValueError(f"Unknown Codex Desktop route: {route}")
    path = _config_path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    for provider_id in PROVIDER_IDS.values():
        lines = _without_section(lines, f"[model_providers.{provider_id}]")
        lines = _without_section(lines, f"[model_providers.{provider_id}.auth]")
    provider_id = PROVIDER_IDS[route]
    _set_root(lines, "model", provider.model if model is None else model)
    _set_root(lines, "model_provider", provider_id)
    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend(
        [
            "",
            f"[model_providers.{provider_id}]",
            f"name = {json.dumps(provider.label)}",
            f"base_url = {json.dumps(provider.base_url)}",
            'wire_api = "responses"',
            "",
            f"[model_providers.{provider_id}.auth]",
            f"command = {json.dumps(str(project_cfg.VENV_PYTHON))}",
            f'args = ["-m", "scripts.launchers.coding_agent.codex_token", {json.dumps(route)}]',
            f"cwd = {json.dumps(str(project_cfg.BASE_DIR))}",
            "timeout_ms = 5000",
            "refresh_interval_ms = 0",
        ]
    )
    atomic.write_text(path, "\n".join(lines) + "\n")
    return path


def active_route(client: agent_clients.CodexStartupRequestClientSettings | None = None) -> str | None:
    """The local or nonlocal route currently selected in Codex Desktop's config."""
    try:
        text = _config_path(client).read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'(?m)^\s*model_provider\s*=\s*["\']?(repo_local|repo_nonlocal)["\']?', text)
    if match is None:
        return None
    return "local" if match.group(1) == PROVIDER_IDS["local"] else "nonlocal"


def launch(client: agent_clients.CodexStartupRequestClientSettings | None = None) -> None:
    """Open the repository workspace in the installed Codex Desktop app."""
    selected = _client(client)
    result = subprocess.run(
        [str(selected.exe), "app", str(project_cfg.BASE_DIR)],
        cwd=str(project_cfg.BASE_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        raise RuntimeError(f"Codex Desktop failed to open: {lines[-1] if lines else result.returncode}")


def _is_desktop_process(info: dict[str, object]) -> bool:
    name = str(info.get("name") or "").lower()
    executable = str(info.get("exe") or "").replace("\\", "/").lower()
    return name in {"chatgpt.exe", "codex.exe"} and "windowsapps/openai.codex_" in executable


def running() -> bool:
    """Whether Codex Desktop has a running packaged app process."""
    return any(_is_desktop_process(proc.info) for proc in psutil.process_iter(["name", "exe"]))


def stop() -> bool:
    """Close running Codex Desktop processes. True when at least one was stopped."""
    stopped = False
    for proc in psutil.process_iter(["name", "exe"]):
        if not _is_desktop_process(proc.info):
            continue
        try:
            proc.kill()
            stopped = True
        except (OSError, psutil.Error):
            continue
    return stopped
