"""Shared paths and environment setup for the AI project.

- Llama build selection belongs in `launcher_config.py`
- This module only owns project paths, model dirs, HF env vars
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# This file lives in the project's shared config package.
# three levels up from scripts/config reaches the repository root
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# --- CORE PATHS ---

DATA_DIR = BASE_DIR / "data"
FRAMEWORKS_DIR = BASE_DIR / "frameworks"
BENCHMARK_TOOLS_DIR = FRAMEWORKS_DIR / "benchmarks"
SCRIPTS_DIR = BASE_DIR / "scripts"
# the one environment every command runs from. Uv's default location, so no env var is needed
VENV_DIR = BASE_DIR / ".venv"
# the one platform detection. Executable names and the venv layout derive from these
# here, so call sites spell a stem (``llama-server``) and never an OS suffix or folder
IS_WINDOWS = sys.platform == "win32"
EXE_SUFFIX = ".exe" if IS_WINDOWS else ""
VENV_BIN_DIR = VENV_DIR / ("Scripts" if IS_WINDOWS else "bin")
VENV_PYTHON = VENV_BIN_DIR / f"python{EXE_SUFFIX}"
LIBHSA_NAME = "hsa-runtime64.dll" if IS_WINDOWS else "hsa-runtime64.so.1"
BAT_DIR = BASE_DIR / "bat"
ENV_FILE = DATA_DIR / ".env"
# git's commit message file, read by the commit-msg privacy hook
COMMIT_EDITMSG_PATH = BASE_DIR / ".git" / "COMMIT_EDITMSG"

LOCAL_OVERLAY_DIR = DATA_DIR / "local_overlay"
VOICES_DIR = DATA_DIR / "voices"
OUTPUT_DIR = Path(os.environ.get("AI_OUTPUT_DIR") or DATA_DIR / "output")
# clips that wait on a human judgment call live here, apart from run evidence cleanup prunes
JUDGMENT_DIR = OUTPUT_DIR / "video" / "judgment"
TESTS_DIR = SCRIPTS_DIR / "tests"
CONFIG_DIR = SCRIPTS_DIR / "config"
# run evidence and runtime state live under one root, apart from source and from the weight/install
#   `data/` tree: browsable, unbounded, and `scripts/` stays source-sized
RUNS_DIR = BASE_DIR / "runs"
# the graph plugin needs this name at its canonical path. It is untracked runtime output
GRAPHIFY_OUT_DIR = BASE_DIR / "graphify-out"
GRAPHIFY_GRAPH = GRAPHIFY_OUT_DIR / "graph.json"
STATE_DIR = RUNS_DIR / "state"
GENERATED_DIR = STATE_DIR / "generated"
LOGS_DIR = Path(os.environ.get("AI_LOGS_DIR") or STATE_DIR / "logs")
CACHE_DIR = STATE_DIR / "cache"
TEST_CASES_DIR = TESTS_DIR / "cases"
TEMP_DIR = STATE_DIR / "temp"
TEMP_RUNS_DIR = TEMP_DIR / "runs"
SHARED_STATE_DIR = STATE_DIR / "shared"
SHARED_LOGS_DIR = LOGS_DIR / "shared"
REVIEW_LOGS_DIR = SHARED_LOGS_DIR / "review"
SHARED_CACHE_DIR = CACHE_DIR / "shared"
SHARED_GENERATED_DIR = GENERATED_DIR / "shared"
CODECHARTA_JSON = SHARED_GENERATED_DIR / "codecharta" / "cc.json"
SIMILARITY_CODE_DIR = SHARED_GENERATED_DIR / "similarity" / "code"
MODELS_CONFIG_DIR = CONFIG_DIR / "models"
NOTES_DIR = BASE_DIR / "notes"
AGENTS_DIR = BASE_DIR / ".agents"
GENERATED_LANGUAGE_MATRIX_PAGE = CONFIG_DIR / "notes" / "GENERATED-LANGUAGE-MATRIX.md"
SDCPP_OUTPUT_DIR = OUTPUT_DIR / "images" / "sdcpp"
TOOLS_DIR = SCRIPTS_DIR / "tools"
REVIEW_DIR = SCRIPTS_DIR / "review"
REGISTRIES_DIR = REVIEW_DIR / "registries"
GENERATED_TESTS_PAGE = TESTS_DIR / "GENERATED-TESTS.md"
GENERATED_CHECKS_PAGE = REGISTRIES_DIR / "GENERATED-CHECKS.md"
GENERATED_REPORTERS_PAGE = REGISTRIES_DIR / "GENERATED-REPORTERS.md"
GENERATED_COMPLEXITY_DEBT_PAGE = REGISTRIES_DIR / "GENERATED-COMPLEXITY-DEBT.md"
DUPLICATE_BASELINE = REGISTRIES_DIR / "duplicate-baseline.json"
SEMICOLON_BASELINE = REGISTRIES_DIR / "semicolon-baseline.json"
FILE_LENGTH_BASELINE = REGISTRIES_DIR / "file-length-baseline.json"
IMPORT_FLOORS_BASELINE = REGISTRIES_DIR / "import-floors-baseline.json"
LAUNCHER_CONFIG_PATH = CONFIG_DIR / "launcher_config.py"
# the engine roster is a render of config/shared/inference_engines.yaml, kept beside the runner it documents
GENERATED_ENGINES_PAGE = SCRIPTS_DIR / "benchmarks" / "inference_engines" / "GENERATED-LLM-ENGINES.md"
# the capability matrix reads run evidence, so its page lives with the test notes it summarizes
GENERATED_CAPABILITY_PAGE = TESTS_DIR / "notes" / "GENERATED-CAPABILITY-MATRIX.md"
# the default-stack justification is a render of config/shared/default_stack.yaml, kept at the notes root
GENERATED_DEFAULT_STACK_PAGE = BASE_DIR / "notes" / "GENERATED-DEFAULT-STACK.md"
TEST_OUTPUT_DIR = RUNS_DIR / "tests"
BENCHMARK_OUTPUT_DIR = DATA_DIR / "benchmarks"
# runtime data and run evidence, not source. The tree tools and the gate subtract these from the
#   source total, so each caller reads this instead of spelling the paths out
EVIDENCE_DIRS = (STATE_DIR, TEST_OUTPUT_DIR, BENCHMARK_OUTPUT_DIR)
EVIDENCE_TREES = tuple(path.relative_to(BASE_DIR).as_posix() for path in EVIDENCE_DIRS)

# --- ENVIRONMENT LOADING ---

# Load env vars at import time so all scripts can use config.HF_TOKEN
load_dotenv(str(ENV_FILE))

HF_TOKEN = os.environ.get("HF_TOKEN")
# local service credentials stay in data/.env, never in tracked config
KOBOLD_ADMIN_PASSWORD = os.environ.get("KOBOLD_ADMIN_PASSWORD") or ""


# --- HUGGINGFACE CACHE ---

HF_HOME_DIR = DATA_DIR / "huggingface"  # HF cache root (HF_HUB_DIR env var)
HF_MODELS_DIR = HF_HOME_DIR / "models"  # Downloaded model files root

# Set HF env vars BEFORE any huggingface_hub imports
# HF_HOME is the permanent Windows env var. HF_HUB_DIR is set here for runtime
os.environ["HF_HOME"] = str(HF_HOME_DIR)
os.environ["HF_HUB_DIR"] = str(HF_HOME_DIR)
# The hub cache must stay out of HF_MODELS_DIR: component model folders are the only
#   registered children there, and a cache root would read as an unowned model folder
os.environ["HF_HUB_CACHE"] = str(HF_HOME_DIR / "hub")


# PER-FRAMEWORK PATHS
# (model dirs, install dirs, and exe paths grouped together per framework)


@dataclass(frozen=True)
class ComponentPaths:
    key: str
    framework_override: str | None = None
    models_override: str | None = None
    state_in_framework: str | None = None
    models_in_state: str | None = None

    @property
    def framework_dir(self) -> Path:
        return FRAMEWORKS_DIR / (self.framework_override or self.key)

    @property
    def models_dir(self) -> Path:
        if self.models_in_state:
            return self.state_dir / self.models_in_state
        return DATA_DIR / self.models_override if self.models_override else HF_MODELS_DIR / self.key

    @property
    def launcher_dir(self) -> Path:
        return SCRIPTS_DIR / "launchers" / self.key

    @property
    def config_dir(self) -> Path:
        return CONFIG_DIR / self.key

    @property
    def state_dir(self) -> Path:
        if self.state_in_framework:
            return self.framework_dir / self.state_in_framework
        return STATE_DIR / self.key

    @property
    def logs_dir(self) -> Path:
        return LOGS_DIR / self.key

    @property
    def cache_dir(self) -> Path:
        return CACHE_DIR / self.key

    @property
    def generated_dir(self) -> Path:
        return GENERATED_DIR / self.key


COMPONENTS = {
    key: ComponentPaths(key)
    for key in (
        "asr",
        "asr/whispercpp",
        "asr/parakeetcpp",
        "asr/handy",
        "asr/shared",
        "asr/nemo-speechcpp",
        "asr/speechcpp",
        "audiocpp",
        "audiocpp/additions/espeak-ng",
        "audiocpp/additions/mecab",
        "avalon",
        "llamacpp",
        "loom",
        "koboldcpp",
        "sdcpp",
        "coding_agent/pi",
        "coding_agent/deepseek",
        "coding_agent/ohmypi",
        "coding_agent/littlecoder",
        "coding_agent/nanocoder",
        "coding_agent/shared",
        "shared",
        "workbench",
        "coding_agent/gaiacpp",
        "localai",
        "text-generation-webui",
        "benchmarks",
    )
}
COMPONENTS.update(
    {
        "llamacpp": ComponentPaths(
            "llamacpp", framework_override="llm/llamacpp", models_override="huggingface/models/llm"
        ),
        "avalon": ComponentPaths("avalon", framework_override="llm/avalon"),
        "loom": ComponentPaths("loom", framework_override="llm/loom"),
        # model servers share one root: they all wrap other engines rather than being one themselves
        "koboldcpp": ComponentPaths(
            "koboldcpp", framework_override="llm/koboldcpp", models_override="huggingface/models/llm/chat_models"
        ),
        "lemonade_server": ComponentPaths("lemonade_server", framework_override="llm/lemonade_server"),
        "localai": ComponentPaths("localai", framework_override="llm/LocalAI"),
        "text-generation-webui": ComponentPaths(
            "text-generation-webui", framework_override="llm/text-generation-webui"
        ),
        "asr/handy": ComponentPaths("asr/handy", state_in_framework="app/Data", models_in_state="models"),
        "asr/llamacpp": ComponentPaths("asr/llamacpp", framework_override="llamacpp"),
        "asr/koboldcpp": ComponentPaths("asr/koboldcpp", framework_override="llm/koboldcpp"),
        "asr/audiocpp": ComponentPaths("asr/audiocpp", framework_override="audiocpp"),
        "comfyui": ComponentPaths("comfyui", models_override="videogen"),
        # embedding weights serve the duplicate check, not a chat runtime
        "embeddings": ComponentPaths("embeddings", models_override="huggingface/models/embedding"),
        # benchmark corpora are downloaded reference audio, not model weights
        "benchmarks": ComponentPaths("benchmarks", models_override="benchmarks"),
        "strata": ComponentPaths("strata", framework_override="llm/strata"),
    }
)
# App-managed weights not represented by individual download entries.
MODEL_DISCOVERY_SUBDIRS = {"strata": "models", "asr/handy": ""}


def component(key: str) -> ComponentPaths:
    return COMPONENTS[key]


def framework_install_dir(name: str) -> Path:
    owners = [key for key in COMPONENTS if name == key or name.startswith(key + "/")]
    if not owners:
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe framework path: {name}")
        return FRAMEWORKS_DIR / relative
    key = max(owners, key=len)
    suffix = name[len(key) :].lstrip("/")
    return component(key).framework_dir / suffix


def model_destination(key: str, filename: str) -> str:
    return (component(key).models_dir.relative_to(DATA_DIR) / filename).as_posix()


def exe_name(stem: str) -> str:
    """Executable file name for this OS: ``llama-server.exe`` on Windows, ``llama-server`` elsewhere."""
    return f"{stem}{EXE_SUFFIX}"


COMFYUI_FRAMEWORK_DIR = component("comfyui").framework_dir
COMFYUI_ROCM_DIR = COMFYUI_FRAMEWORK_DIR / "rocm"
COMFYUI_OUTPUT_DIR = COMFYUI_ROCM_DIR / "output"
COMFYUI_MODELS_DIR = component("comfyui").models_dir


# --- audiocpp (AUDIOCPP / audio generation) ---
AUDIOCPP_FRAMEWORK_DIR = component("audiocpp").framework_dir
AUDIOCPP_MODELS_DIR = component("audiocpp").models_dir
AUDIOCPP_ROCM_DIR = AUDIOCPP_FRAMEWORK_DIR / "rocm"
AUDIOCPP_ROCM_BIN_DIR = AUDIOCPP_ROCM_DIR
AUDIOCPP_VULKAN_DIR = AUDIOCPP_FRAMEWORK_DIR / "vulkan"
AUDIOCPP_VULKAN_BIN_DIR = AUDIOCPP_VULKAN_DIR
AUDIOCPP_BIN_DIR = AUDIOCPP_VULKAN_BIN_DIR
AUDIOCPP_SERVER_EXE = AUDIOCPP_BIN_DIR / exe_name("audiocpp_server")

# --- avalon (llama.cpp fork for Qwen3.8-Flash-Next, benchmark engine) ---
AVALON_FRAMEWORK_DIR = component("avalon").framework_dir
AVALON_BIN_DIR = AVALON_FRAMEWORK_DIR / "build" / "bin"
AVALON_SERVER_EXE = AVALON_BIN_DIR / exe_name("llama-server")
AVALON_MODELS_DIR = component("avalon").models_dir
AVALON_MTP_GGUF = AVALON_MODELS_DIR / "mtp" / "mtp-Qwen3.8-Flash-Next-shared-IQ3K-IQ4NL-FR65k.gguf"

# --- strata (app-managed GGUF weights, served by the Strata engine or Avalon) ---
STRATA_MODELS_DIR = component("strata").models_dir

# --- koboldcpp (release unpacked once into its install tree) ---
KOBOLDCPP_FRAMEWORK_DIR = component("koboldcpp").framework_dir
KOBOLDCPP_EXE = KOBOLDCPP_FRAMEWORK_DIR / exe_name("koboldcpp-launcher")

# --- llamacpp (LLM inference) ---
# Build dir selection lives in launcher_config.py (LLAMACPP_BUILDS /
#   ACTIVE_LLAMACPP_BUILD) - single place deciding the active build
# Only the model dir is tracked here
LLAMACPP_FRAMEWORK_DIR = component("llamacpp").framework_dir
LLAMACPP_ROCM_LEMONADE_DIR = LLAMACPP_FRAMEWORK_DIR / "rocm/lemonade"
LLAMACPP_SPEECH_UI_DIR = LLAMACPP_FRAMEWORK_DIR / "additions/speech-ui"
HANDY_APP_DIR = component("asr/handy").framework_dir / "app"
LLMS_MODELS_DIR = component("llamacpp").models_dir
LLMS_CODING_MODELS_DIR = LLMS_MODELS_DIR / "coding_models"
LLMS_MULTILINGUAL_MODELS_DIR = LLMS_MODELS_DIR / "multilingual_models"

# --- sdcpp (Stable Diffusion) ---
SDCPP_FRAMEWORK_DIR = component("sdcpp").framework_dir
SDCPP_MODELS_DIR = component("sdcpp").models_dir
SDCPP_ROCM_DIR = SDCPP_FRAMEWORK_DIR / "rocm"
SDCPP_VULKAN_DIR = SDCPP_FRAMEWORK_DIR / "vulkan"
# Windows-only data sits under data/windows, so the rest of the shared data folder stays
#   operating-system neutral and one copy serves both operating systems on this machine
WINDOWS_DATA_DIR = DATA_DIR / "windows"
# shared ROCm runtime: sd.cpp and the AudioCpp ROCm release both load their HIP libraries from it.
# Windows uses the downloaded TheRock dist. Linux uses the system ROCm install root.
ROCM_DIST_DIR = (
    WINDOWS_DATA_DIR / "ROCm" / "therock-dist-windows-gfx110X-all-10.2.0a20260927"
    if IS_WINDOWS
    else Path(os.environ.get("AMD_ROCM_ROOT") or "/opt/rocm")
)
ROCM_SDK_BIN_DIR = ROCM_DIST_DIR / "bin"
# the downloaded Windows Vulkan SDK, used when VULKAN_SDK does not point at an install
VULKAN_SDK_DIR = WINDOWS_DATA_DIR / "VulkanSDK" / "1.4.357.0"

# --- WINDOWS HOST TOOLS (machine-local installs, never model weights) ---
# Each binding reads an env override first so a tester's machine stops being baked into code.
# The .env file loads at import, so these can live there alongside HF_TOKEN.
AMD_ROCM_PROGRAM_ROOT = Path(
    os.environ.get("AMD_ROCM_ROOT") or ("C:/Program Files/AMD/ROCm" if IS_WINDOWS else "/opt/rocm")
)
VSWHERE_EXE = Path(
    os.environ.get("VSWHERE_PATH") or "C:/Program Files (x86)/Microsoft Visual Studio/Installer/vswhere.exe"
)
WINDOWS_KITS_ROOT = Path(os.environ.get("WINDOWS_KITS_ROOT") or "C:/Program Files (x86)/Windows Kits/10")
WINDOWS_SDK_VERSION = os.environ.get("WINDOWS_SDK_VERSION") or "10.0.26100.0"
VS_BUILDTOOLS_ROOT = Path(
    os.environ.get("VS_BUILDTOOLS_ROOT") or "C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools"
)
MSVC_VERSION = os.environ.get("MSVC_VERSION") or "14.44.35207"
MSVC_ROOT = Path(os.environ.get("MSVC_ROOT") or VS_BUILDTOOLS_ROOT / "VC" / "Tools" / "MSVC" / MSVC_VERSION)
RC_EXE = Path(os.environ.get("RC_PATH") or WINDOWS_KITS_ROOT / "bin" / WINDOWS_SDK_VERSION / "x64" / "rc.exe")
