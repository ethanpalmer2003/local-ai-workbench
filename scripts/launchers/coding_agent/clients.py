"""Coding client settings: Pi, the smaller harnesses, DeepSeek, and the Strata service they drive."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from scripts.config import paths as config_paths
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import packages as pi_packages
from scripts.config.shared import contexts
from scripts.launchers.launcher_base import LLAMACPP_API_KEY_ENV


def _runtime_command() -> str:
    """The Bun executable Pi and its helper scripts run under.

    The npm install puts a `bun.cmd` shim on PATH, which a list-form Windows process cannot
    start, so resolve the real `bun.exe` beside it. A standalone install keeps the same name
    under the user profile.
    """
    standalone = Path.home() / ".bun" / "bin" / project_cfg.exe_name("bun")
    if standalone.is_file():
        return str(standalone)
    shim = shutil.which("bun")
    if shim:
        installed = Path(shim).parent / "node_modules" / "bun" / "bin" / project_cfg.exe_name("bun")
        if installed.is_file():
            return str(installed)
    return "bun"


@dataclass
class SharedStartupRequestCodingClientSettings:
    entry: Path
    agent_dir: Path
    runtime_cmd: str = _runtime_command()
    packages: tuple[Path, ...] = ()
    additional_tools: tuple[str, ...] = ()
    cli_args: tuple[str, ...] = ()
    extensions: tuple[Path, ...] = pi_packages.local_extensions()

    model: str = "qwen3.8-27b"


PI_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=pi_packages.package_path(pi_packages.manifest()["core_package"]) / "dist" / "cli.js",
    agent_dir=project_cfg.component("coding_agent/pi").state_dir / "agent",
    packages=pi_packages.package_paths(),
    additional_tools=tuple(pi_packages.manifest()["default_tools"]),
    cli_args=pi_packages.cli_args(),
)


def _strata_profile() -> tuple[Path, str]:
    """Tracked profile file plus the model name recorded inside it."""
    folder = project_cfg.component("strata").config_dir
    path = folder / "strata.json"
    fallback = "swift-qwen4-35b-a3b-gsq-iq3_s"
    try:
        document = config_paths.load_json(path)
        entry = (document.get("models") or {}).get("swift") or document
        return path, str(entry.get("model_name") or fallback)
    except (OSError, ValueError):
        return path, fallback


_STRATA_CONFIG_PATH, _STRATA_MODEL_NAME = _strata_profile()

# The one named coding-agent default model. The profile file records which saved runtime it names.
DEFAULT_CODING_AGENT_MODEL = _STRATA_MODEL_NAME


@dataclass
class StrataStartupServiceSettings:
    control_dir: Path = project_cfg.component("strata").framework_dir / "control"
    # Profile file is the tracked default. Its own model_name decides which saved runtime the launcher targets
    config_path: Path = _STRATA_CONFIG_PATH
    model: str = "swift-qwen4-35b-a3b-gsq-iq3_s"
    model_name: str = DEFAULT_CODING_AGENT_MODEL
    port: int = 18501
    startup_timeout_s: float = 180


STRATA_SERVICE = StrataStartupServiceSettings()


LITTLECODER_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.component("coding_agent/littlecoder").framework_dir
    / "node_modules/little-coder/bin/little-coder.mjs",
    agent_dir=project_cfg.component("coding_agent/littlecoder").state_dir / "agent",
)


OHMYPI_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.component("coding_agent/ohmypi").framework_dir / "omp-windows-x64.exe",
    agent_dir=project_cfg.component("coding_agent/ohmypi").state_dir / "agent",
)
NANOCODER_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.component("coding_agent/nanocoder").framework_dir
    / "node_modules/@nanocollective/nanocoder/dist/cli.js",
    agent_dir=project_cfg.component("coding_agent/nanocoder").state_dir,
)


# --- DeepSeek Harness (optional coding client) ---


# The harness ships @deepseek-ai/dsh-llm-pi-ai mounted dormant: it registers
#   no provider routes until a `providers` section names them. DSH_* below is
#   the local llama.cpp route that makes the running llama-server selectable
#   from the harness model picker, alongside the DeepSeek routes
# default_context_window is the shared quick size (scripts/config/shared/contexts.py), the ctx-size the
#   active LLAMACPP_PROFILES entries launch with
@dataclass
class DeepseekStartupRequestClientSettings:
    home: Path = project_cfg.component("coding_agent/deepseek").state_dir
    exe: Path = project_cfg.component("coding_agent/deepseek").framework_dir / "DeepSeek Harness.exe"
    profile: str = "desktop"
    route: str = "llamacpp"
    display_name: str = "llama.cpp (local)"
    api_key_env: str = LLAMACPP_API_KEY_ENV
    default_context_window: int = contexts.QUICK
    default_max_tokens: int = 32768
    # the idle timeout covers the gap before the first token, which is where a
    #   lazily started server spends its whole load. The adapter's own 5 minute
    #   default is not enough headroom for a cold 27B
    stream_idle_timeout_ms: int = 600000

    def patch_path(self, profile: str | None = None) -> Path:
        return self.home / "profiles" / (profile or self.profile) / "cordis.patch.yml"


DEEPSEEK_CLIENT = DeepseekStartupRequestClientSettings()
