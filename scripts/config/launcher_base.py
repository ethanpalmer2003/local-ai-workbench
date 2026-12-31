"""Service settings every launcher shares: modes, generic startup, and llama.cpp builds."""

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from scripts.config import local_overlay
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.config.models.catalog import path as model_path
from scripts.config.models.ids import ModelId
from scripts.config.speech.both.audiocpp import server as audio_server_cfg
from scripts.shared.platform import api as platform_api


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


class WorkbenchLaunchMode(str, Enum):
    CONSOLE = "console"
    HEADLESS = "headless"


class FreeHandWindowMode(str, Enum):
    FULL = "full"
    HALF = "half"


@dataclass
class GenericStartupWarmupSettings:
    attempts: int = 60
    request_timeout_s: float = 15
    retry_interval_s: float = 1


@dataclass
class GenericStartupLaunchSettings:
    console_terminal_mode: ConsoleTerminalLaunchMode = ConsoleTerminalLaunchMode.SPLIT_INDEPENDENT
    existing_service_policy: ExistingServicePolicy = ExistingServicePolicy.KILL
    temp_dir: Path = project_cfg.TEMP_ROOT / "launch"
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


def _workbench_launch_mode() -> WorkbenchLaunchMode:
    raw = local_overlay.setting("workbench.launch_mode", WorkbenchLaunchMode.CONSOLE.value)
    try:
        return WorkbenchLaunchMode(raw)
    except ValueError:
        return WorkbenchLaunchMode.CONSOLE


@dataclass(frozen=True)
class WorkbenchStartupSettings:
    """The local dashboard. Model-free on startup. Loopback unless a LAN bind is requested with a token."""

    host: str = "127.0.0.1"
    port: int = 5099
    launch_mode: WorkbenchLaunchMode = WorkbenchLaunchMode.CONSOLE


WORKBENCH = WorkbenchStartupSettings(launch_mode=_workbench_launch_mode())


def _freehand_window_mode() -> FreeHandWindowMode:
    raw = local_overlay.setting("freehand.window_mode", FreeHandWindowMode.HALF.value)
    try:
        return FreeHandWindowMode(raw.strip().lower())
    except (AttributeError, ValueError):
        return FreeHandWindowMode.HALF


@dataclass(frozen=True)
class FreeHandStartupSettings:
    """The managed FreeHand desktop window layout when it starts."""

    window_mode: FreeHandWindowMode = FreeHandWindowMode.HALF


FREEHAND = FreeHandStartupSettings(window_mode=_freehand_window_mode())


@dataclass(frozen=True)
class OpenWebuiStartupSettings:
    """Optional Open WebUI chat front end, separate from PolyStrata's 8080 proxy."""

    listen_ip: str = "127.0.0.1"
    port: int = 8082
    internal_port: int = 8083


OPEN_WEBUI = OpenWebuiStartupSettings()


@dataclass
class LlamacppStartupBuild:
    bin_dir: Path
    extra_args: dict[str, str] = field(default_factory=dict)
    env: dict[str, str | None] = field(default_factory=dict)
    default_profile: str | None = None
    unsupported_server_args: tuple[str, ...] = ()


_HRX_RUNTIME_DIR = project_cfg.component("hrx").framework_dir / "runtime"
LLAMACPP_BUILDS: dict[str, LlamacppStartupBuild] = {
    "hrx": LlamacppStartupBuild(
        bin_dir=_HRX_RUNTIME_DIR,
        extra_args={"device": "HRX0"},
        env={
            "ROCR_VISIBLE_DEVICES": "1",
            "ROCR_USE_PM4": "1",
            "HSA_OVERRIDE_GFX_VERSION": None,
            "IREE_HAL_AMDGPU_LIBHSA_PATH": str(_HRX_RUNTIME_DIR / project_cfg.LIBHSA_NAME),
            **platform_api.hrx_runtime_environment(_HRX_RUNTIME_DIR),
        },
        default_profile="qwen4",
        unsupported_server_args=("reasoning-effort",),
    ),
    "vulkan-stable": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "vulkan-stable", extra_args={}),
    "vulkan": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "vulkan", extra_args={}),
    "rocm-lemonade": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_ROCM_LEMONADE_DIR),
    "rocm-rdna": LlamacppStartupBuild(bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna/build/bin", extra_args={}),
    "rdna-vulkan": LlamacppStartupBuild(
        bin_dir=project_cfg.LLAMACPP_FRAMEWORK_DIR / "rdna/build-vulkan/bin", extra_args={}
    ),
}

LLAMACPP_DEFAULT_BUILD: str = os.environ.get("LLAMACPP_DEFAULT_BUILD") or "vulkan"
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

    model: Path = model_cfg.path(model_cfg.ModelId.EMBEDDINGS_EMBEDDINGGEMMA_2_Q8_0_UNSLOTH)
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
        return LLAMACPP_BUILDS[self.build].bin_dir / project_cfg.exe_name("llama-server")

    @property
    def env(self) -> dict[str, str | None]:
        return dict(LLAMACPP_BUILDS[self.build].env)


EMBEDDINGS_SERVER = EmbeddingsServerSettings()


LLAMACPP_ACTIVE_CODING_AGENT_PROFILE = "qwen4"


@dataclass(kw_only=True)
class LlamacppStartupServiceSettings(GenericStartupServiceSettings):
    idle_timeout_s: int = 900
    ready_timeout_s: int = 120
    verbosity: int = 4


LLAMACPP_SERVICE = LlamacppStartupServiceSettings(
    mode=ServiceMode.PROXY, listen_ip="127.0.0.1", port=9931, internal_port=9932
)


LLAMACPP_INI_DIR = project_cfg.component("llamacpp").config_dir


LLAMACPP_SERVER_ARGS = {"--load-mode": "none", "-fa": "on", "--reasoning-preserve": True}

AUDIOCPP_SERVER_ARGS: dict[str, str] = {"config": str(audio_server_cfg.CONFIG_PATH)}


@dataclass(kw_only=True)
class SdcppStartupRequestServiceSettings(GenericStartupServiceSettings):
    """Startup and request model defaults. Request labels do not hot-swap the checkpoint."""

    model: str
    build: str


SDCPP_SERVICE = SdcppStartupRequestServiceSettings(
    mode=ServiceMode.PROXY,
    enabled=False,
    listen_ip="127.0.0.1",
    port=1234,
    internal_port=1235,
    model="nova3d-q4",
    build="vulkan",
)
SDCPP_BUILDS = {"rocm": project_cfg.SDCPP_ROCM_DIR, "vulkan": project_cfg.SDCPP_VULKAN_DIR}
COMFYUI_PORT = 8188
COMFYUI_INTERNAL_PORT = 8189

_SDCPP_RECORDS = (
    ("nova3d-q4", str(model_path(ModelId.IMAGEGEN_NOVA3DCGXL_ILV90_Q4_K)), "nova3d", {}),
    (
        "flux3-klein-q4",
        str(model_path("imagegen/flux-3-image-klein-UD-Q4_K_XL")),
        "flux3klein/distilled",
        {
            "diffusion-model": str(model_path("imagegen/flux-3-image-klein-UD-Q4_K_XL")),
            "llm": str(model_path("imagegen/qwen3vl-4b-UD-Q4_K_XL")),
            "vae": str(model_path("imagegen/flux2-vae")),
        },
    ),
    (
        "qwen-image-2-1-turbo-q4",
        str(model_path("imagegen/qwen-image-2.1-turbo-Q4_K_M")),
        "qwen21/turbo",
        {
            "diffusion-model": str(model_path("imagegen/qwen-image-2.1-turbo-Q4_K_M")),
            "llm": str(model_path("imagegen/qwen3vl-8b-UD-Q4_K_XL")),
            "llm_vision": str(model_path("imagegen/qwen3vl-8b-mmproj-q8_0")),
            "vae": str(model_path("imagegen/qwen-image-2.1-vae")),
            "sigmas": "qwen-image-2.1-turbo",
            "steps": 8,
            "cfg-scale": 1.0,
        },
    ),
    (
        "krea-2-turbo-q4",
        str(model_path("imagegen/krea-2-turbo-q4-k-m")),
        "krea2/turbo",
        {
            "diffusion-model": str(model_path("imagegen/krea-2-turbo-q4-k-m")),
            "llm": str(model_path("imagegen/qwen3vl-4b-UD-Q4_K_XL")),
            "vae": str(model_path("imagegen/wan-2-1-vae")),
            "steps": 8,
            "cfg-scale": 1.0,
        },
    ),
    (
        "kromoss-q4",
        str(model_path("imagegen/kromoss-q4-k-m")),
        "moss/kromoss",
        {
            "diffusion-model": str(model_path("imagegen/kromoss-q4-k-m")),
            "llm": str(model_path("imagegen/qwen3-5-9b-q4-k-m")),
            "vae": str(model_path("imagegen/flux2-vae-small")),
            "tokenizer": str(model_path("imagegen/moss-tokenizer-qwen3-5")),
            "steps": 8,
            "cfg-scale": 1.0,
        },
    ),
    (
        "z-image-turbo-q4",
        str(model_path("imagegen/z-image-turbo-Q4_K_M")),
        "zimage/turbo",
        {
            "diffusion-model": str(model_path("imagegen/z-image-turbo-Q4_K_M")),
            "llm": str(model_path("imagegen/qwen3-4b-instruct-2507-UD-Q4_K_XL")),
            "vae": str(model_path("imagegen/z-image-vae")),
            "steps": 8,
            "cfg-scale": 1.0,
        },
    ),
    (
        "anima-turbo-q4",
        str(model_path("imagegen/anima-turbo-v1.2b-Q4_K_M")),
        "anima/turbo",
        {
            "diffusion-model": str(model_path("imagegen/anima-turbo-v1.2b-Q4_K_M")),
            "llm": str(model_path("imagegen/qwen3-06b-base-Q4_K_M")),
            "vae": str(model_path("imagegen/qwen-image-vae")),
            "steps": 8,
            "cfg-scale": 1.0,
            "sampling-method": "euler",
        },
    ),
    (
        "animagine-xl-4-q4",
        str(model_path("imagegen/animagine-xl-4-Q4_K_S")),
        "animagine/xl4",
        {
            "m": str(model_path("imagegen/animagine-xl-4-Q4_K_S")),
            "steps": 28,
            "cfg-scale": 5.0,
            "sampling-method": "dpm++2m",
        },
    ),
    (
        "ming-image-02-q4",
        str(model_path("imagegen/ming-image-0.2-design-Q4_K_M")),
        "ming/design",
        {
            "diffusion-model": str(model_path("imagegen/ming-image-0.2-design-Q4_K_M")),
            "llm": str(model_path("imagegen/ming-image-0.2-design-te-Q4_K_M")),
            "vae": str(model_path("imagegen/ming-image-vae")),
            "tokenizer": str(model_path("imagegen/ming-image-tokenizer")),
            "steps": 11,
            "cfg-scale": 1.0,
            "sampling-method": "euler",
            "flow-shift": 6.0,
            "backend": "te=cpu",
        },
    ),
)
SDCPP_PROFILES = {name: (path, key) for name, path, key, _args in _SDCPP_RECORDS}
SDCPP_MODELS = {name: path for name, path, _key, _args in _SDCPP_RECORDS}
SDCPP_MODEL_KEYS = {name: key for name, _path, key, _args in _SDCPP_RECORDS}
SDCPP_MODEL_ARGS = {name: args for name, _path, _key, args in _SDCPP_RECORDS if args}
SDCPP_LORA_DIR = project_cfg.IMAGEGEN_MODELS_DIR / "lora"

SDCPP_SERVER_ARGS: dict[str, object] = {
    "m": SDCPP_MODELS[str(SDCPP_SERVICE.model)],
    "lora-model-dir": str(SDCPP_LORA_DIR),
    "diffusion-fa": True,
}

LLAMACPP_API_KEY_ENV = "LLAMACPP_API_KEY"
LLAMACPP_API_KEY_NOOP = "noop"


def llama_base_url(port: int | None = None) -> str:
    return f"http://127.0.0.1:{LLAMACPP_SERVICE.port if port is None else port}/v1"
