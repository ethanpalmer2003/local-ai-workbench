"""Service settings every launcher shares: modes, generic startup, llama.cpp builds and clients."""

import os
import shutil
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from scripts.config import paths as config_paths
from scripts.config import project_config as project_cfg
from scripts.config.audiocpp import server as audio_server_cfg
from scripts.config.coding_agents.pi import packages as pi_packages
from scripts.config.models import api as model_cfg
from scripts.config.models.catalog import path as model_path
from scripts.config.models.ids import ModelId
from scripts.config.shared import contexts

# deliberate re-export: consumers read it as cfg.LLAMACPP_PROFILES
from scripts.launchers.llamacpp.llamacpp_profiles import LLAMACPP_PROFILES as LLAMACPP_PROFILES

# --- GENERIC PATHS AND LAUNCH SETTINGS ---


VENV_PYTHON = project_cfg.VENV_DIR / "Scripts" / "python.exe"


class ServiceMode(str, Enum):
    SERVER = "server"
    PROXY = "proxy"


class ConsoleTerminalLaunchMode(str, Enum):
    SPLIT_INDEPENDENT = "split-independent"
    SPLIT_DEPENDENT = "split-dependent"
    MERGE = "merge"


class ExistingServicePolicy(str, Enum):
    KILL = "kill"
    REUSE = "reuse"
    ERROR = "error"


@dataclass
class GenericStartupWarmupSettings:
    attempts: int = 60
    request_timeout_s: float = 15
    retry_interval_s: float = 1


@dataclass
class GenericStartupLaunchSettings:
    console_terminal_mode: ConsoleTerminalLaunchMode = ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT
    existing_service_policy: ExistingServicePolicy = ExistingServicePolicy.KILL
    temp_dir: Path = project_cfg.component("shared").cache_dir / "launch"
    warmup_policy: GenericStartupWarmupSettings = field(default_factory=GenericStartupWarmupSettings)


def _existing_service_policy() -> ExistingServicePolicy:
    """Let a parent process hand a safer policy to launcher workers it spawns."""
    value = os.environ.get("AI_EXISTING_SERVICE_POLICY", ExistingServicePolicy.KILL.value).strip().lower()
    try:
        return ExistingServicePolicy(value)
    except ValueError:
        return ExistingServicePolicy.KILL


LAUNCH = GenericStartupLaunchSettings(existing_service_policy=_existing_service_policy())


@dataclass(kw_only=True)
class GenericStartupServiceSettings:
    mode: ServiceMode
    listen_ip: str
    port: int
    internal_port: int
    enabled: bool = True
    warmup: bool = True


@dataclass(frozen=True)
class WorkbenchStartupSettings:
    """The local dashboard. Loopback only and model-free on startup."""

    host: str = "127.0.0.1"
    port: int = 5099


WORKBENCH = WorkbenchStartupSettings()


# --- LLAMACPP SETTINGS ---


@dataclass
class LlamacppStartupBuild:
    bin_dir: Path
    extra_args: dict[str, str] = field(default_factory=dict)
    env: dict[str, str | None] = field(default_factory=dict)
    default_profile: str | None = None
    unsupported_server_args: tuple[str, ...] = ()


# Named llama.cpp builds. Selecting one (--llama-cpp-build or
#   ACTIVE_LLAMACPP_BUILD) resolves its dir plus build-specific server args
#   (e.g. spec-decoding flags only the custom build supports)
# A raw --llama-cpp-dir bypasses extra_args unless it matches one of these dirs
LLAMACPP_BUILDS: dict[str, LlamacppStartupBuild] = {
    "hrx": LlamacppStartupBuild(
        bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "additions/hrx/runtime",
        extra_args={"device": "HRX0"},
        env={
            "ROCR_VISIBLE_DEVICES": "1",
            "ROCR_USE_PM4": "1",
            "HSA_OVERRIDE_GFX_VERSION": None,
            "IREE_HAL_AMDGPU_LIBHSA_PATH": str(
                project_cfg.LLAMACPP_FRAMEWORK_DIR / "additions/hrx/runtime/hsa-runtime64.dll"
            ),
        },
        default_profile="inkling",
        unsupported_server_args=("reasoning-effort",),
    ),
    # v1.1.0 release pin: the nightly published with the v1.1.0 tag (b12774), installed from its
    #   win-vulkan zip rather than built. Chosen as the fallback, so it should come out if it faults.
    "vulkan-1.1.0": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "vulkan-1.1.0", extra_args={}),
    # v1.0.0 release pin (nightly b12359), kept for A/B against the rolling vulkan build
    "vulkan": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "vulkan", extra_args={}),
    # Unsloth's fork is retired: mainline runs Inkling 2 Mini from the Mainline_Support copy
    "rocm-lemonade": LlamacppStartupBuild(
        bin_dir=project_cfg.LLAMACPP_ROCM_LEMONADE_DIR,
        # The Ryzen iGPU is ROCm1 and reports system RAM as free VRAM. The backend initializes
        #   every visible device, so it faults while the context is built even when --device limits
        #   tensor placement. Hiding the iGPU at the HIP level is what makes b1375 load. Index 0 is
        #   the discrete card in --list-devices order.
        env={"HIP_VISIBLE_DEVICES": "0"},
    ),
    # both RDNA-boosts builds are parked: measured slower than the plain Vulkan default on the 27B pair
    "rocm-rdna": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna/build/bin", extra_args={}),
    "rdna-vulkan": LlamacppStartupBuild(
        bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna/build-vulkan/bin", extra_args={}
    ),
}

# One llama.cpp default for every use: coding, embeddings and the Kobold external arm all resolve
#   through `llamacpp_build()`, so one build runs unless a use case overrides it.
# The rolling `vulkan` build is the default from b12590: a 24-text embedding request and a 27B
#   re-prefill both answered 200 on it, which are the two faults that held the v1.0.0 pin.
# v1.0.0 stays installed as the fallback, selectable without a code edit through the same
#   environment override, and ROCm still collapses past a 64K read
#   ([builds](../config/llamacpp/BUILDS.md)).
LLAMACPP_DEFAULT_BUILD: str = os.environ.get("LLAMACPP_DEFAULT_BUILD") or "vulkan"
# Per-use overrides read from the environment. Unset means "follow the llama.cpp default"
LLAMACPP_CODING_BUILD: str | None = os.environ.get("LLAMACPP_CODING_BUILD") or None
LLAMACPP_EMBEDDINGS_BUILD: str | None = os.environ.get("LLAMACPP_EMBEDDINGS_BUILD") or None

_BUILD_OVERRIDES: dict[str, str | None] = {"coding": LLAMACPP_CODING_BUILD, "embeddings": LLAMACPP_EMBEDDINGS_BUILD}


def llamacpp_build(use: str = "coding") -> str:
    """The build id a use case runs: its override when set, otherwise the one llama.cpp default."""
    if use not in _BUILD_OVERRIDES:
        raise ValueError(f"Unknown llama.cpp use case: {use}")
    chosen = _BUILD_OVERRIDES[use] or LLAMACPP_DEFAULT_BUILD
    if chosen not in LLAMACPP_BUILDS:
        raise ValueError(f"LLAMACPP_{use.upper()}_BUILD names an unknown build: {chosen}")
    return chosen


@dataclass
class EmbeddingsServerSettings:
    """llama.cpp serving one embedding model, used by the documentation duplicate check.

    The build follows the llama.cpp default unless `LLAMACPP_EMBEDDINGS_BUILD` names another
    one, and its build-specific environment comes with it.
    """

    model: Path = model_cfg.path(model_cfg.ModelId.EMBEDDINGS_EMBEDDINGGEMMA_2_Q8_0)
    port: int = 8791
    context: int = 4096
    batch: int = 4096
    pooling: str = "mean"
    startup_timeout_s: float = 90.0

    @property
    def build(self) -> str:
        return llamacpp_build("embeddings")

    @property
    def exe(self) -> Path:
        return LLAMACPP_BUILDS[self.build].bin_dir / "llama-server.exe"

    @property
    def env(self) -> dict[str, str | None]:
        return dict(LLAMACPP_BUILDS[self.build].env)


EMBEDDINGS_SERVER = EmbeddingsServerSettings()


LLAMACPP_ACTIVE_CODING_AGENT_PROFILE = "inkling"


@dataclass(kw_only=True)
class LlamacppStartupServiceSettings(GenericStartupServiceSettings):
    idle_timeout_s: int = 900
    ready_timeout_s: int = 120
    verbosity: int = 4


LLAMACPP_SERVICE = LlamacppStartupServiceSettings(
    mode=ServiceMode.SERVER, listen_ip="127.0.0.1", port=9931, internal_port=9932
)


LLAMACPP_INI_DIR = project_cfg.component("llamacpp").config_dir
# INI keys are llama-server flags without leading dashes (build_server_args
#   in llamacpp.py re-adds them via build_cli_args)
# Unknown keys pass straight through and llama-server rejects them

# llama-server log threshold (`-lv N`): 0 generic, 1 error, 2 warning, 3 info,
#   4 trace, 5 debug. Messages above the threshold are dropped
# 4 records native fit estimates, GPU offload, and buffer allocations for the
#   shared memory report. 3 omits these details in the installed build

# Fixed server flags (keys carry their dashes, see build_cli_args)
# Flag-only switches are True-valued entries, and build_cli_args emits them bare
# CLI flags. Request-related flags establish initial server defaults.
# a model-specific reasoning effort belongs on the profile, not here: one global value cannot be
#   right for every chat template, and a template that rejects it fails at startup
LLAMACPP_SERVER_ARGS = {
    # "--device": "ROCm0",
    "--load-mode": "none",
    "-fa": "on",
    "--reasoning-preserve": True,
}

# Native server JSON for AudioCpp. Model modes are edited directly in that file
AUDIOCPP_SERVER_ARGS: dict[str, str] = {"config": str(audio_server_cfg.CONFIG_PATH)}


# "server" = sd-server.exe only (no wrapping). "proxy" adds the prompt-wrapping proxy
@dataclass(kw_only=True)
class SdcppStartupRequestServiceSettings(GenericStartupServiceSettings):
    """Startup and request model defaults. Request labels do not hot-swap the checkpoint."""

    model: str
    build: str


SDCPP_SERVICE = SdcppStartupRequestServiceSettings(
    mode=ServiceMode.PROXY,
    enabled=False,
    listen_ip="0.0.0.0",
    port=1234,
    internal_port=1235,
    model="nova3d-q4",
    build="vulkan",
)
SDCPP_BUILDS = {"rocm": project_cfg.SDCPP_ROCM_DIR, "vulkan": project_cfg.SDCPP_VULKAN_DIR}

# Named models -> checkpoint path. The `m` server arg picks which one loads. sd-server.exe loads one
#   model at a time, so the proxy's model field is API compatibility rather than hot-swapping
SDCPP_MODELS = {"nova3d-q4": str(model_path(ModelId.SDCPP_NOVA3DCGXL_ILV90_Q4_K))}
SDCPP_LORA_DIR = project_cfg.SDCPP_MODELS_DIR / "lora"

# Raw args passed straight to sd-server.exe on startup: model load and executable options only
SDCPP_SERVER_ARGS: dict[str, object] = {
    "m": SDCPP_MODELS[str(SDCPP_SERVICE.model)],
    "lora-model-dir": str(SDCPP_LORA_DIR),
    "diffusion-fa": True,
}

# llama-server authenticates nothing, but clients that speak the OpenAI API
#   refuse to send a request without a key. Every local client resolves this
#   same name to this same ignored value
LLAMACPP_API_KEY_ENV = "LLAMACPP_API_KEY"
LLAMACPP_API_KEY_NOOP = "noop"

# what llama-server binds when a proxy owns the client-facing port


def llama_base_url(port: int | None = None) -> str:
    return f"http://127.0.0.1:{LLAMACPP_SERVICE.port if port is None else port}/v1"


# "server" = llama-server.exe on `port`, clients talk to it directly
# "proxy"  = llamacpp_proxy.py on `port`, llama-server on `internal-port`:
#   the proxy answers /health and /v1/models from configuration without loading
#   anything, starts the server on the first request that needs the model, and
#   stops it again after `idle-timeout-s` with nothing in flight


# --- coding clients ---


def _runtime_command() -> str:
    """The Bun executable Pi and its helper scripts run under.

    The npm install puts a `bun.cmd` shim on PATH, which a list-form Windows process cannot
    start, so resolve the real `bun.exe` beside it. A standalone install keeps the same name
    under the user profile.
    """
    standalone = Path.home() / ".bun" / "bin" / "bun.exe"
    if standalone.is_file():
        return str(standalone)
    shim = shutil.which("bun")
    if shim:
        installed = Path(shim).parent / "node_modules" / "bun" / "bin" / "bun.exe"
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
    agent_dir=project_cfg.component("coding_agents/pi").state_dir / "agent",
    packages=pi_packages.package_paths(),
    additional_tools=tuple(pi_packages.manifest()["default_tools"]),
    cli_args=pi_packages.cli_args(),
)


def _strata_profile() -> tuple[Path, str]:
    """Tracked profile file plus the model name recorded inside it."""
    folder = project_cfg.component("strata").config_dir
    path = folder / "qwen4.json"
    fallback = "qwen4-35b-a3b-ud-iq4_xs"
    try:
        return path, str(config_paths.load_json(path).get("model_name") or fallback)
    except (OSError, ValueError):
        return path, fallback


_STRATA_CONFIG_PATH, _STRATA_MODEL_NAME = _strata_profile()


@dataclass
class StrataStartupServiceSettings:
    control_dir: Path = project_cfg.component("strata").framework_dir / "control"
    # Profile file is the tracked default. Its own model_name decides which saved runtime the launcher targets
    config_path: Path = _STRATA_CONFIG_PATH
    model: str = "qwen4-35b-a3b-ud-iq4_xs"
    model_name: str = _STRATA_MODEL_NAME
    port: int = 18501
    startup_timeout_s: float = 180


STRATA_SERVICE = StrataStartupServiceSettings()


LITTLECODER_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.FRAMEWORKS_DIR
    / "coding_agents"
    / "littlecoder"
    / "node_modules"
    / "little-coder"
    / "bin"
    / "little-coder.mjs",
    agent_dir=project_cfg.component("coding_agents/littlecoder").state_dir / "agent",
)


OHMYPI_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.FRAMEWORKS_DIR / "coding_agents" / "ohmypi" / "omp-windows-x64.exe",
    agent_dir=project_cfg.component("coding_agents/ohmypi").state_dir / "agent",
)
NANOCODER_CLIENT = SharedStartupRequestCodingClientSettings(
    entry=project_cfg.FRAMEWORKS_DIR
    / "coding_agents"
    / "nanocoder"
    / "node_modules"
    / "@nanocollective"
    / "nanocoder"
    / "dist"
    / "cli.js",
    agent_dir=project_cfg.component("coding_agents/nanocoder").state_dir,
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
    home: Path = project_cfg.component("coding_agents/deepseek").state_dir
    exe: Path = project_cfg.FRAMEWORKS_DIR / "coding_agents" / "deepseek" / "DeepSeek Harness.exe"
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
