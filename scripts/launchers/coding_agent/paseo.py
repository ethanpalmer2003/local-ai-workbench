"""Run the managed Paseo daemon and CLI with this repository's coding providers.

Paseo's home lives under the coding-agent framework state. Provider overrides route Goose,
Codex and OpenCode through the repository wrappers so their isolated state, OpenCode Go route
and guard hooks stay in one owner.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as agent_settings
from scripts.shared.io import atomic

COMPONENT = project_cfg.component("coding_agent/paseo")
INSTALL_DIR = COMPONENT.framework_dir
PASEO_HOME = COMPONENT.state_dir
PASEO_BIN = INSTALL_DIR / "node_modules/@getpaseo/cli/bin/paseo"


def _provider_command(harness: str, *args: str) -> list[str]:
    module = "scripts.launchers.coding_agent.paseo_provider"
    return [str(project_cfg.VENV_PYTHON), "-m", module, harness, *args]


def provider_overrides() -> dict[str, dict[str, object]]:
    """Paseo provider entries that keep the repository wrappers and isolated homes."""
    pythonpath = {"PYTHONPATH": str(project_cfg.BASE_DIR)}
    model = agent_settings.NONLOCAL_CODING_AGENT_MODEL
    label = agent_settings.NONLOCAL_CODING_AGENT_LABEL
    deepseek = [{"id": model, "label": label, "isDefault": True}]
    goose_models = [{"id": f"openai/{model}", "label": label, "isDefault": True}]
    opencode_id = f"{agent_settings.NONLOCAL_CODING_AGENT_PROVIDER}/{model}"
    opencode_models = [{"id": opencode_id, "label": label, "isDefault": True}]
    return {
        "goose": {
            "command": _provider_command("goose", "acp"),
            "env": {**pythonpath, "GOOSE_PATH_ROOT": str(agent_settings.GOOSE_CLIENT.home)},
            "models": goose_models,
        },
        "codex": {
            "command": _provider_command("codex"),
            "env": {**pythonpath, "CODEX_HOME": str(agent_settings.CODEX_CLIENT.home)},
            "models": deepseek,
        },
        "opencode": {"command": _provider_command("opencode"), "env": pythonpath, "models": opencode_models},
        "pi": {"enabled": False},
    }


def write_config(home: Path | None = None) -> Path:
    """Merge provider overrides and relay opt-in into the local Paseo config."""
    root = PASEO_HOME if home is None else home
    root.mkdir(parents=True, exist_ok=True)
    path = root / "config.json"
    data: dict[str, object] = {}
    if path.is_file():
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data = loaded
    data.setdefault("$schema", "https://paseo.sh/schemas/paseo.config.v1.json")
    data.setdefault("version", 1)
    daemon = data.setdefault("daemon", {})
    if not isinstance(daemon, dict):
        daemon = {}
        data["daemon"] = daemon
    relay = daemon.setdefault("relay", {})
    if not isinstance(relay, dict):
        relay = {}
        daemon["relay"] = relay
    relay.setdefault("enabled", True)
    features = data.setdefault("features", {})
    if not isinstance(features, dict):
        features = {}
        data["features"] = features
    for name in ("dictation", "voiceMode"):
        section = features.setdefault(name, {})
        if not isinstance(section, dict):
            section = {}
            features[name] = section
        section.setdefault("enabled", False)
    agents = data.setdefault("agents", {})
    if not isinstance(agents, dict):
        agents = {}
        data["agents"] = agents
    providers = agents.setdefault("providers", {})
    if not isinstance(providers, dict):
        providers = {}
        agents["providers"] = providers
    providers.update(provider_overrides())
    atomic.write_text(path, json.dumps(data, indent=2) + "\n")
    return path


def paseo_command(args: list[str], home: Path | None = None) -> list[str]:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js not found on PATH; Paseo needs Node 22 or newer")
    if not PASEO_BIN.is_file():
        raise RuntimeError(f"Paseo CLI missing at {PASEO_BIN}; run update_frameworks --only coding_agent/paseo")
    return [node, str(PASEO_BIN), "--home", str(PASEO_HOME if home is None else home), *args]


def daemon_environment() -> dict[str, str]:
    """Keep the repository modules importable for Paseo provider diagnostics and launches."""
    env = os.environ.copy()
    base = str(project_cfg.BASE_DIR)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = base if not existing else base + os.pathsep + existing
    return env


def parse_args(argv: list[str] | None = None) -> list[str]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paseo_args", nargs=argparse.REMAINDER, help="Paseo CLI arguments. defaults to daemon start")
    return parser.parse_args(argv).paseo_args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    write_config()
    env = daemon_environment()
    if args:
        command = paseo_command(args)
        return subprocess.run(command, cwd=project_cfg.BASE_DIR, env=env, check=False).returncode
    started = subprocess.run(
        paseo_command(["daemon", "start"]), cwd=project_cfg.BASE_DIR, env=env, check=False
    ).returncode
    if started:
        return started
    return subprocess.run(paseo_command(["daemon", "pair"]), cwd=project_cfg.BASE_DIR, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
