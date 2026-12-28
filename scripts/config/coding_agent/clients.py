"""Coding client settings: Pi, the smaller harnesses, DeepSeek, and the Strata service they drive.

The one named coding-agent default model is stored here. The profile file records which saved
runtime it names. DeepSeek Harness ships @deepseek-ai/dsh-llm-pi-ai mounted dormant: it registers no
provider routes until a `providers` section names them.

`DSH_*` below is the local llama.cpp route that makes a running llama-server selectable from the
harness model picker, alongside the DeepSeek routes. `default_context_window` is the shared repo
context size from the config contexts module, the `ctx-size` active `LLAMACPP_PROFILES` entries launch with.
"""

import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from scripts.config import paths as config_paths
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent.pi import packages as pi_packages
from scripts.config.launcher_base import LLAMACPP_API_KEY_ENV
from scripts.config.shared import contexts
from scripts.shared.platform import api as platform_api


def _runtime_command() -> str:
    """The Bun executable Pi and its helper scripts run under.

    Resolve the real `bun.exe` behind the Windows shim: workspace tool copy first, then the
    user profile or npm sibling.
    """
    workspace = project_cfg.TOOL_BIN_DIR / project_cfg.exe_name("bun")
    if workspace.is_file():
        return str(workspace)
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


PI_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=pi_packages.package_path(pi_packages.manifest()["core_package"]) / "dist" / "cli.js",
    agent_dir=project_cfg.component("coding_agent/pi").state_dir / "agent",
    packages=pi_packages.package_paths(),
    additional_tools=tuple(pi_packages.manifest()["default_tools"]),
    cli_args=pi_packages.cli_args(),
)

OPPI_EXTENSION = project_cfg.component("coding_agent/oppi").framework_dir / "extension" / "oppi.ts"

OPPI_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=PI_CLIENT.entry,
    agent_dir=project_cfg.component("coding_agent/oppi").state_dir / "agent",
    packages=PI_CLIENT.packages,
    additional_tools=PI_CLIENT.additional_tools,
    cli_args=(*pi_packages.cli_args(), "--extension", str(OPPI_EXTENSION)),
)


@dataclass
class GooseStartupRequestClientSettings:
    """Isolated goose state root and the installed executable."""

    home: Path = project_cfg.component("coding_agent/goose").state_dir
    exe: Path = project_cfg.component("coding_agent/goose").framework_dir / project_cfg.exe_name("goose")

    @property
    def desktop_exe(self) -> Path:
        return self.exe.parent / "desktop" / "dist-windows" / project_cfg.exe_name("Goose")


@dataclass
class CodexStartupRequestClientSettings:
    """CODEX_HOME under the coding-agent state tree, with hooks and provider config generated there."""

    home: Path = project_cfg.component("coding_agent/codex").state_dir / "home"
    framework_dir: Path = project_cfg.component("coding_agent/codex").framework_dir

    @property
    def exe(self) -> Path:
        managed = self.framework_dir / project_cfg.exe_name("codex")
        if managed.is_file():
            return managed
        found = platform_api.codex_cli()
        if found is None:
            raise FileNotFoundError("Codex CLI not found; set CODEX_CLI or install Codex")
        return found


GOOSE_CLIENT = GooseStartupRequestClientSettings()

CODEX_CLIENT = CodexStartupRequestClientSettings()


@dataclass
class FreehandStartupRequestClientSettings:
    """FREEHAND_HOME under the coding-agent state tree, with config and guard hooks generated there."""

    home: Path = project_cfg.component("coding_agent/freehand").state_dir / "home"
    framework_dir: Path = project_cfg.component("coding_agent/freehand").framework_dir

    @property
    def app_dir(self) -> Path:
        folder = "win-unpacked" if platform_api.EXECUTABLE_SUFFIX == ".exe" else "linux-unpacked"
        return self.framework_dir / "desktop" / "dist" / folder

    @property
    def exe(self) -> Path:
        return self.app_dir / project_cfg.exe_name("Freehand")

    @property
    def cli(self) -> Path:
        base = self.framework_dir / ".venv"
        for parts in (("Scripts", "freehand.exe"), ("bin", "freehand")):
            candidate = base.joinpath(*parts)
            if candidate.is_file():
                return candidate
        raise FileNotFoundError("FreeHand CLI not found under its framework .venv")


FREEHAND_CLIENT = FreehandStartupRequestClientSettings()


@dataclass(frozen=True)
class NonlocalProviderSettings:
    """One OpenAI-compatible nonlocal provider."""

    provider: str
    label: str
    base_url: str
    key_envs: tuple[str, ...]
    model: str
    model_label: str
    session_header: str | None = None
    context_window: int | None = None

    @property
    def key_env(self) -> str:
        return self.key_envs[0]

    def available_key(self) -> str | None:
        for name in self.key_envs:
            value = os.environ.get(name)
            if value:
                return value
        return None

    def api_key(self) -> str:
        value = self.available_key()
        if value:
            return value
        missing = " or ".join(self.key_envs)
        location = project_cfg.ENV_FILE.relative_to(project_cfg.BASE_DIR).as_posix()
        raise RuntimeError(f"{self.label} API key missing: set {missing} in {location} for nonlocal harnesses")

    def goose_headers(self) -> dict[str, str]:
        headers = {"User-Agent": "goose"}
        if self.session_header:
            headers[self.session_header] = str(uuid.uuid4())
        return headers


@dataclass(frozen=True)
class NonlocalRouteSettings:
    """The selected nonlocal provider, model and display label."""

    provider: NonlocalProviderSettings
    model: str
    label: str

    @property
    def opencode_model(self) -> str:
        return f"{self.provider.provider}/{self.model}"

    def api_key(self) -> str:
        return self.provider.api_key()


NONLOCAL_PROVIDERS = {
    "openrouter": NonlocalProviderSettings(
        provider="openrouter",
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        key_envs=("OPENROUTER_API_KEY", "OPENROUTER_KEY"),
        model="deepseek/deepseek-v4.1-flash-1214",
        model_label="DeepSeek V4.1 Flash",
        context_window=1_000_000,
    ),
    "opencode-go": NonlocalProviderSettings(
        provider="opencode-go",
        label="OpenCode Go",
        base_url="https://opencode.ai/inference/go/openai/v1",
        key_envs=("OPENCODE_API_KEY", "OPENCODE_KEY"),
        model="deepseek-v4.1-flash",
        model_label="DeepSeek V4.1 Flash",
        session_header="x-opencode-session",
        context_window=1_000_000,
    ),
    "commandcode": NonlocalProviderSettings(
        provider="commandcode",
        label="Command Code",
        base_url="https://api.commandcode.ai/provider/v1",
        key_envs=("COMMANDCODE_KEY", "COMMANDCODE_API_KEY"),
        model="deepseek/deepseek-v4.1-flash",
        model_label="DeepSeek V4.1 Flash",
        context_window=1_000_000,
    ),
}
NONLOCAL_PROVIDER = "commandcode"
NONLOCAL_CODING_AGENT = NonlocalRouteSettings(
    provider=NONLOCAL_PROVIDERS[NONLOCAL_PROVIDER],
    model=NONLOCAL_PROVIDERS[NONLOCAL_PROVIDER].model,
    label=NONLOCAL_PROVIDERS[NONLOCAL_PROVIDER].model_label,
)
DEFAULT_LOCAL_HARNESS = "oppi"
DEFAULT_NONLOCAL_HARNESS = "freehand"
NONLOCAL_COMPACTION_FRACTION = 0.5
NONLOCAL_CONTEXT_WINDOW = int(NONLOCAL_PROVIDERS[NONLOCAL_PROVIDER].context_window or contexts.REPO_WORK)
NONLOCAL_COMPACTION_LIMIT = int(NONLOCAL_CONTEXT_WINDOW * NONLOCAL_COMPACTION_FRACTION)


def _strata_profile() -> tuple[Path, str]:
    """Tracked profile file plus the model name recorded inside it."""
    folder = project_cfg.component("strata").config_dir
    path = folder / "strata.json"
    fallback = "qwen4-35b-a3b-ud-iq4_xs"
    try:
        document = config_paths.load_json(path)
        entry = (document.get("models") or {}).get("qwen4") or document
        return path, str(entry.get("model_name") or fallback)
    except (OSError, ValueError):
        return path, fallback


_STRATA_CONFIG_PATH, _STRATA_MODEL_NAME = _strata_profile()

DEFAULT_CODING_AGENT_MODEL = _STRATA_MODEL_NAME


@dataclass
class StrataStartupServiceSettings:
    """Profile file is the tracked default. Its own model_name decides which saved runtime the launcher targets."""

    control_dir: Path = project_cfg.component("strata").framework_dir / "control"
    config_path: Path = _STRATA_CONFIG_PATH
    model: str = "qwen4-35b-a3b-ud-iq4_xs"
    model_name: str = DEFAULT_CODING_AGENT_MODEL
    port: int = 18501
    startup_timeout_s: float = 180


STRATA_SERVICE = StrataStartupServiceSettings()


POLYSTRATA_API_KEY_ENV = "POLYSTRATA_API_KEY"


@dataclass
class PolyStrataStartupServiceSettings:
    """The default coding backend's external service endpoint."""

    port: int = 8080
    launcher: str = project_cfg.repo_relative(
        project_cfg.component("polystrata").framework_dir / "terminal" / "run-qwen4-ud-iq4_xs.bat"
    )
    startup_timeout_s: float = 180


POLYSTRATA_SERVICE = PolyStrataStartupServiceSettings()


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


@dataclass
class DeepseekStartupRequestClientSettings:
    """the idle timeout covers the gap before the first token, which is where a.

    lazily started server spends its whole load. The adapter's own 5 minute
    default is not enough headroom for a cold 27B.
    """

    home: Path = project_cfg.component("coding_agent/deepseek").state_dir
    exe: Path = project_cfg.component("coding_agent/deepseek").framework_dir / "DeepSeek Harness.exe"
    profile: str = "desktop"
    route: str = "llamacpp"
    display_name: str = "llama.cpp (local)"
    api_key_env: str = LLAMACPP_API_KEY_ENV
    default_context_window: int = contexts.REPO_WORK
    default_max_tokens: int = 32768
    stream_idle_timeout_ms: int = 600000

    def patch_path(self, profile: str | None = None) -> Path:
        return self.home / "profiles" / (profile or self.profile) / "cordis.patch.yml"


DEEPSEEK_CLIENT = DeepseekStartupRequestClientSettings()
