"""Shared paths and environment setup for the AI project."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from src.shared.platform import api as platform_api
from src.shared.platform.executables import which_executable

BASE_DIR = Path(__file__).resolve().parent.parent.parent


DATA_DIR = Path(os.environ.get("AI_DATA_DIR") or BASE_DIR / "data")
FRAMEWORKS_DIR = BASE_DIR / "frameworks"
BENCHMARK_TOOLS_DIR = FRAMEWORKS_DIR / "benchmarks"
SRC_DIR = BASE_DIR / "src"
BIN_DIR = BASE_DIR / "bin"
SCRIPTS_DIR = BASE_DIR / "scripts"
BATCH_DIRS = (BIN_DIR, SCRIPTS_DIR)
VENV_DIR = BASE_DIR / ".venv"
VENV_BIN_DIR = VENV_DIR / platform_api.VENV_DIRECTORY_NAME
VENV_PYTHON = VENV_BIN_DIR / f"python{platform_api.EXECUTABLE_SUFFIX}"
LIBHSA_NAME = platform_api.HSA_LIBRARY_NAME
POLYSTRATA_LAUNCHER = BIN_DIR / "windows" / "browser" / "launch_polystrata.bat"
COMFYUI_LAUNCHER = BIN_DIR / "windows" / "browser" / "comfyui" / "launch_comfyui.bat"
BUILD_FRAMEWORKS_BATCH = SCRIPTS_DIR / "windows" / "build_frameworks.bat"
ENV_FILE = DATA_DIR / ".env"
COMMIT_EDITMSG_PATH = BASE_DIR / ".git" / "COMMIT_EDITMSG"

LOCAL_OVERLAY_DIR = DATA_DIR / "local_overlay"
VOICES_DIR = DATA_DIR / "voices"
OUTPUT_DIR = Path(os.environ.get("AI_OUTPUT_DIR") or DATA_DIR / "output")
JUDGMENT_DIR = OUTPUT_DIR / "videogen" / "judgment"
TESTS_DIR = SRC_DIR / "tests"
CONFIG_DIR = SRC_DIR / "config"
LAUNCHERS_DIR = SRC_DIR / "launchers"
DOWNLOAD_DIR = SRC_DIR / "download"
SHARED_DIR = SRC_DIR / "shared"
BENCHMARKS_DIR = SRC_DIR / "benchmarks"
RUNS_DIR = BASE_DIR / "runs"
GRAPHIFY_OUT_DIR = BASE_DIR / "graphify-out"
GRAPHIFY_GRAPH = GRAPHIFY_OUT_DIR / "graph.json"
STATE_DIR = RUNS_DIR / "state"
PLATFORM_DATA_DIR = Path(os.environ.get("AI_PLATFORM_DATA_DIR") or STATE_DIR / "platform")
OPEN_WEBUI_DATA_DIR = STATE_DIR / "open-webui"
FRAMEWORK_STATE_DIR = RUNS_DIR / "framework-state"
SHARED_STATE_ROOT = RUNS_DIR / "shared-state"
GENERATED_DIR = SHARED_STATE_ROOT / "generated"
LOGS_DIR = Path(os.environ.get("AI_LOGS_DIR") or SHARED_STATE_ROOT / "logs")
CACHE_DIR = SHARED_STATE_ROOT / "cache"
TEST_CASES_DIR = TESTS_DIR / "cases"
TEMP_ROOT = RUNS_DIR / "temp"
WORKBENCH_AUTOSTART_LOG = TEMP_ROOT / "workbench-autostart.log"
TEMP_DIR = TEMP_ROOT
TEMP_RUNS_DIR = TEMP_ROOT / "test-runs"
DOWNLOADS_DIR = TEMP_ROOT / "downloads"
SCRATCH_DIR = TEMP_ROOT / "scratch"
SHARED_STATE_DIR = SHARED_STATE_ROOT / "shared"
POPULARITY_CACHE = SHARED_STATE_DIR / "popularity.json"
SHARED_LOGS_DIR = LOGS_DIR / "shared"
REVIEW_LOGS_DIR = SHARED_LOGS_DIR / "review"
SHARED_CACHE_DIR = CACHE_DIR / "shared"
SHARED_GENERATED_DIR = GENERATED_DIR / "shared"
STAGE_RUNS_DIR = SHARED_STATE_DIR / "logs" / "runs"
CODECHARTA_JSON = SHARED_GENERATED_DIR / "codecharta" / "cc.json"
SIMILARITY_CODE_DIR = SHARED_GENERATED_DIR / "similarity" / "code"
MODELS_CONFIG_DIR = CONFIG_DIR / "models"
FUTURE_MODELS_PATH = MODELS_CONFIG_DIR / "future_models.yaml"
PI_GUARDS_EXTENSION = CONFIG_DIR / "coding_agent" / "pi" / "extensions" / "project-guards.ts"
DOCS_DIR = BASE_DIR / "docs"
AGENTS_DIR = BASE_DIR / ".agents"
AGENTS_INSTRUCTIONS = AGENTS_DIR / "AGENTS.md"
AGENTS_RULES_DIR = AGENTS_DIR / "rules"
AGENTS_SKILLS_DIR = AGENTS_DIR / "skills"
TEMPLATES_DIR = AGENTS_DIR / "templates"
REVIEW_TEMPLATES_DIR = TEMPLATES_DIR / "review"
BENCHMARK_TEMPLATES_DIR = TEMPLATES_DIR / "benchmarks"
HARNESS_DIR = BASE_DIR / "harness"
HEAVY_TREES_FILE = HARNESS_DIR / "policies" / "heavy_trees.json"
EVENT_GUARD = HARNESS_DIR / "guards" / "event_guard.mjs"
FREEHAND_GUARD = HARNESS_DIR / "guards" / "freehand_guard.mjs"
GUARD_STATE_RELATIVE = Path("state") / "guards"
LAUNCH_OWNERS_FILE = STATE_DIR / "launches" / "owners.json"
TOOL_RUNTIME_DIR = STATE_DIR / "tools"
TOOL_BIN_DIR = TOOL_RUNTIME_DIR / "bin"
TOOL_UV_DIR = TOOL_RUNTIME_DIR / "uv"
TOOL_UV_TOOLS_DIR = TOOL_UV_DIR / "tools"
os.environ.setdefault("UV_TOOL_DIR", str(TOOL_UV_TOOLS_DIR))
TOOL_QMD_DIR = TOOL_RUNTIME_DIR / "qmd"
TOOL_BUN_DIR = TOOL_RUNTIME_DIR / "bun"
PI_WEB_RUNTIME_DIR = TOOL_RUNTIME_DIR / "pi-web"


def bun_executable() -> str:
    """The Bun executable: workspace tool copy, user install, or PATH shim."""
    workspace = TOOL_BIN_DIR / exe_name("bun")
    if workspace.is_file():
        return str(workspace)
    standalone = Path.home() / ".bun" / "bin" / exe_name("bun")
    if standalone.is_file():
        return str(standalone)
    shim = which_executable("bun")
    if shim:
        installed = Path(shim).parent / "node_modules" / "bun" / "bin" / exe_name("bun")
        return str(installed) if installed.is_file() else shim
    return "bun"


TOOL_BUN_CACHE_DIR = TOOL_BUN_DIR / "install" / "cache"
TOOL_BUN_TRANSPILER_DIR = TOOL_BUN_DIR / "transpiler"
CODEBASE_MEMORY_PYTHON = (
    TOOL_UV_TOOLS_DIR
    / "codebase-memory-mcp"
    / platform_api.VENV_DIRECTORY_NAME
    / f"python{platform_api.EXECUTABLE_SUFFIX}"
)
GRAPHIFY_PYTHON = (
    TOOL_UV_TOOLS_DIR / "graphifyy" / platform_api.VENV_DIRECTORY_NAME / f"python{platform_api.EXECUTABLE_SUFFIX}"
)
QMD_ENTRY = TOOL_QMD_DIR / "dist" / "cli" / "qmd.js"
QMD_CACHE_HOME = DATA_DIR
QMD_MODELS_DIR = DATA_DIR / "qmd" / "models"
GENERATED_LANGUAGE_MATRIX_PAGE = CONFIG_DIR / "docs" / "GENERATED-LANGUAGE-MATRIX.md"
GENERATED_FUTURE_MODELS_PAGE = MODELS_CONFIG_DIR / "GENERATED-FUTURE-MODELS.md"
GENERATED_ASR_ENGINES_PAGE = SRC_DIR / "launchers" / "speech" / "asr" / "GENERATED-ASR-ENGINES.md"
SDCPP_OUTPUT_DIR = OUTPUT_DIR / "images"
MY_IMAGES_DIR = OUTPUT_DIR / "my-images"
TOOLS_DIR = SRC_DIR / "tools"
REVIEW_DIR = SRC_DIR / "review"
REGISTRIES_DIR = REVIEW_DIR / "registries"
GENERATED_TESTS_PAGE = TESTS_DIR / "GENERATED-TESTS.md"
GENERATED_CHECKS_PAGE = REGISTRIES_DIR / "GENERATED-CHECKS.md"
HOOK_TIMING_CONFIG = CONFIG_DIR / "shared" / "runners" / "hook_timing.yaml"
GENERATED_REPORTERS_PAGE = REGISTRIES_DIR / "GENERATED-REPORTERS.md"
GENERATED_COMPLEXITY_DEBT_PAGE = REGISTRIES_DIR / "GENERATED-COMPLEXITY-DEBT.md"
IMPORT_FLOORS_BASELINE = REGISTRIES_DIR / "import-floors-baseline.json"
GENERATED_ENGINES_PAGE = SRC_DIR / "benchmarks" / "inference_engines" / "GENERATED-LLM-ENGINES.md"
GENERATED_EVIDENCE_LADDER_PAGE = SRC_DIR / "benchmarks" / "inference_engines" / "GENERATED-EVIDENCE-LADDER.md"
ENGINE_EVIDENCE_SNAPSHOT = SRC_DIR / "benchmarks" / "inference_engines" / "engine-evidence.json"
GENERATED_CAPABILITY_PAGE = TESTS_DIR / "notes" / "GENERATED-CAPABILITY-MATRIX.md"
GENERATED_DEFAULT_STACK_PAGE = BASE_DIR / "docs" / "GENERATED-DEFAULT-STACK.md"
LANGUAGE_CORPUS_MANIFEST = CONFIG_DIR / "benchmarks" / "language_corpus.json"
LANGUAGE_CORPUS_MODULE = BENCHMARKS_DIR / "language" / "language_corpus.py"
MODEL_MEMORY_PAGE = CONFIG_DIR / "docs" / "MODEL-MEMORY.md"
LLAMACPP_BUILDS_DOC = CONFIG_DIR / "llamacpp" / "BUILDS.md"
SPEECH_UI_DOC = LAUNCHERS_DIR / "llamacpp" / "SPEECH-UI.md"
WORKBENCH_UI_DIR = LAUNCHERS_DIR / "workbench" / "ui"
WORKBENCH_SPEECH_UI_DIR = WORKBENCH_UI_DIR / "speech"
WORKBENCH_BROWSER_UI_DIR = WORKBENCH_UI_DIR / "shared" / "browser"
WORKBENCH_SHARED_CSS = WORKBENCH_UI_DIR / "shared" / "io.css"
SPEECH_ASR_README = LAUNCHERS_DIR / "speech" / "asr" / "README.md"
SERVICE_LIFECYCLE_MODULE = LAUNCHERS_DIR / "shared" / "services" / "service_lifecycle.py"
LLAMACPP_UNLOAD_HELPER = LAUNCHERS_DIR / "llamacpp" / "unload_proxy.py"
STALENESS_MODULE = SHARED_DIR / "io" / "staleness.py"
BUG_HUNT_CASES_MODULE = BENCHMARKS_DIR / "bug_hunt" / "bugs.py"
FEATURE_CASES_MODULE = BENCHMARKS_DIR / "feature_impl" / "cases.py"
EXERCISE_BENCHMARK_TESTS = (
    TEST_CASES_DIR / "shared" / "benchmarks" / "test_bug_hunt.py",
    TEST_CASES_DIR / "shared" / "benchmarks" / "test_feature_impl.py",
    TEST_CASES_DIR / "shared" / "benchmarks" / "test_exercise.py",
)
SPEECH_RATE_TEST_MODULE = TEST_CASES_DIR / "shared" / "benchmarks" / "test_language_corpus.py"
REVIEWS_PAGE = DOCS_DIR / "REVIEWS.md"


def repo_relative(path: Path) -> str:
    """The checkout-relative spelling of an owned path, for messages and manifests."""
    return path.relative_to(BASE_DIR).as_posix()


TEST_OUTPUT_DIR = RUNS_DIR / "tests"
BENCHMARK_OUTPUT_DIR = DATA_DIR / "benchmarks"
EVIDENCE_DIRS = (STATE_DIR, FRAMEWORK_STATE_DIR, SHARED_STATE_ROOT, TEST_OUTPUT_DIR, BENCHMARK_OUTPUT_DIR)
EVIDENCE_TREES = tuple(path.relative_to(BASE_DIR).as_posix() for path in EVIDENCE_DIRS if path.is_relative_to(BASE_DIR))
MINE_GENERATED_ROOTS = (RUNS_DIR, OUTPUT_DIR, BENCHMARK_OUTPUT_DIR)


load_dotenv(str(ENV_FILE))

HF_TOKEN = os.environ.get("HF_TOKEN")
KOBOLD_ADMIN_PASSWORD = os.environ.get("KOBOLD_ADMIN_PASSWORD") or ""


HF_HOME_DIR = DATA_DIR / "huggingface"
HF_MODELS_DIR = HF_HOME_DIR / "models"

os.environ["HF_HOME"] = str(HF_HOME_DIR)
os.environ["HF_HUB_DIR"] = str(HF_HOME_DIR)
os.environ["HF_HUB_CACHE"] = str(HF_HOME_DIR / "hub")


PURPOSE_ROOTS = ("config", "launchers", "download", "tests", "benchmarks", "frameworks", "models", "state")
SPEECH_FRAMEWORK_ROOT = FRAMEWORKS_DIR / "speech"


def _default_mirrors(key: str) -> tuple[str, ...]:
    """Declared mirrors for a component that does not override them."""
    if "/" in key:
        return ("frameworks",)
    if key == "embeddings":
        return ("models",)
    if key == "workbench":
        return ("launchers",)
    if key == "benchmarks":
        return ("config", "frameworks", "models")
    if key == "shared":
        return ("config", "launchers", "download", "tests", "benchmarks", "state")
    return PURPOSE_ROOTS


FRAMEWORK_STATE_PREFIXES = ("coding_agent", "comfyui", "llamacpp", "speech", "strata")


@dataclass(frozen=True)
class ComponentPaths:
    key: str
    framework_override: str | None = None
    models_override: str | None = None
    state_in_framework: str | None = None
    models_in_state: str | None = None
    mirrors: tuple[str, ...] | None = None

    @property
    def declared_mirrors(self) -> tuple[str, ...]:
        """The purpose roots this component declares. Absence is inferable only until declared."""
        return _default_mirrors(self.key) if self.mirrors is None else self.mirrors

    @property
    def framework_dir(self) -> Path:
        return FRAMEWORKS_DIR / (self.framework_override or self.key)

    @property
    def models_dir(self) -> Path:
        if self.models_in_state:
            return self.state_dir / self.models_in_state
        if self.models_override:
            return DATA_DIR / self.models_override
        return DATA_DIR / self.key

    @property
    def launcher_dir(self) -> Path:
        return SRC_DIR / "launchers" / self.key

    @property
    def config_dir(self) -> Path:
        return CONFIG_DIR / self.key

    @property
    def state_dir(self) -> Path:
        if self.state_in_framework:
            return self.framework_dir / self.state_in_framework
        if self.key == "shared":
            return SHARED_STATE_DIR
        if any(self.key == prefix or self.key.startswith(prefix + "/") for prefix in FRAMEWORK_STATE_PREFIXES):
            return FRAMEWORK_STATE_DIR / self.key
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
        "speech/asr",
        "speech/asr/whispercpp",
        "speech/asr/parakeetcpp",
        "speech/asr/shared",
        "speech/asr/nemo-speechcpp",
        "speech/asr/speechcpp",
        "speech/asr/audiocpp",
        "speech/asr/llamacpp",
        "speech/tts/audiocpp",
        "qmd",
        "speech/both/audiocpp",
        "speech/both/audiocpp/additions/espeak-ng",
        "speech/both/audiocpp/additions/mecab",
        "llamacpp",
        "coding_agent/pi",
        "coding_agent/freehand",
        "coding_agent/oppi",
        "coding_agent/codex",
        "coding_agent/shared",
        "coding_agent/commandcode",
        "shared",
    )
}
COMPONENTS.update(
    {
        "llamacpp": ComponentPaths("llamacpp", framework_override="llm/llamacpp", models_override="llm"),
        "shared": ComponentPaths(
            "shared", mirrors=("benchmarks", "config", "download", "frameworks", "launchers", "state", "tests")
        ),
        "avalon": ComponentPaths(
            "avalon", framework_override="llm/avalon", models_override="llm/avalon", mirrors=("frameworks", "models")
        ),
        "loom": ComponentPaths(
            "loom",
            framework_override="llm/loom",
            models_override="llm/loom",
            mirrors=("download", "frameworks", "models"),
        ),
        "koboldcpp": ComponentPaths(
            "koboldcpp",
            framework_override="llm/koboldcpp",
            models_override="llm/chat_models",
            mirrors=("config", "launchers", "tests", "benchmarks", "frameworks", "models"),
        ),
        "sdcpp": ComponentPaths("sdcpp", mirrors=("config", "launchers", "frameworks")),
        "imagegen": ComponentPaths("imagegen", models_override="image", mirrors=("models",)),
        "workbench": ComponentPaths("workbench", mirrors=("launchers",)),
        "lemonade_server": ComponentPaths(
            "lemonade_server", framework_override="llm/lemonade_server", mirrors=("frameworks",)
        ),
        "comfyui": ComponentPaths("comfyui", mirrors=("config", "frameworks", "state")),
        "videogen": ComponentPaths("videogen", models_override="videogen", mirrors=("models",)),
        "embeddings": ComponentPaths("embeddings", models_override="llm/embedding", mirrors=("models",)),
        "speech/asr": ComponentPaths("speech/asr", models_override="asr"),
        "speech/asr/whispercpp": ComponentPaths("speech/asr/whispercpp", models_override="asr"),
        "speech/asr/parakeetcpp": ComponentPaths("speech/asr/parakeetcpp", models_override="asr"),
        "speech/asr/nemo-speechcpp": ComponentPaths("speech/asr/nemo-speechcpp", models_override="asr"),
        "speech/asr/speechcpp": ComponentPaths("speech/asr/speechcpp", models_override="asr"),
        "speech/asr/audiocpp": ComponentPaths("speech/asr/audiocpp", models_override="asr"),
        "speech/tts/audiocpp": ComponentPaths("speech/tts/audiocpp", models_override="tts"),
        "benchmarks": ComponentPaths(
            "benchmarks", models_override="benchmarks", mirrors=("config", "frameworks", "models")
        ),
        "strata": ComponentPaths(
            "strata",
            framework_override="llm/strata",
            models_override="llm/strata",
            mirrors=("config", "launchers", "tests", "frameworks", "models", "state"),
        ),
        "polystrata": ComponentPaths(
            "polystrata", framework_override="llm/polystrata", mirrors=("frameworks", "models")
        ),
        "hrx": ComponentPaths("hrx", mirrors=("frameworks",)),
        "rustingstrata": ComponentPaths(
            "rustingstrata", framework_override="llm/rustingstrata", mirrors=("frameworks",)
        ),
        "coding_agent/commandcode": ComponentPaths("coding_agent/commandcode"),
        "tools": ComponentPaths("tools", mirrors=("state",)),
        "qmd": ComponentPaths("qmd", models_override="qmd/models", mirrors=("models",)),
        "speech/asr/llamacpp": ComponentPaths(
            "speech/asr/llamacpp",
            framework_override="llm/llamacpp",
            models_override="asr",
            mirrors=("launchers", "tests", "frameworks", "models"),
        ),
    }
)
MODEL_DISCOVERY_SUBDIRS: dict[str, str] = {}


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


MODEL_PATH_GROUPS = (
    ("asr/", "speech/asr"),
    ("tts/", "speech/tts/audiocpp"),
    ("image/", "imagegen"),
    ("videogen/", "videogen"),
    ("llm/embedding/", "embeddings"),
    ("llm/chat_models/", "koboldcpp"),
    ("llm/", "llamacpp"),
)


def model_group(label: str) -> str:
    """The component that covers a model label: data path prefix first, then component prefix."""
    for prefix, owner in MODEL_PATH_GROUPS:
        if label.startswith(prefix):
            return owner
    owners = [key for key in COMPONENTS if label.startswith(key + "/")]
    if not owners:
        raise ValueError(f"Model label has no component owner: {label}")
    return max(owners, key=len)


def exe_name(stem: str, suffix: str | None = None) -> str:
    """Executable file name for this OS, including its suffix."""
    return f"{stem}{platform_api.EXECUTABLE_SUFFIX if suffix is None else suffix}"


COMFYUI_FRAMEWORK_DIR = component("comfyui").framework_dir
COMFYUI_ROCM_DIR = COMFYUI_FRAMEWORK_DIR / "rocm"
COMFYUI_OUTPUT_DIR = COMFYUI_ROCM_DIR / "output"
VIDEOGEN_MODELS_DIR = component("videogen").models_dir


AUDIOCPP_FRAMEWORK_DIR = component("speech/both/audiocpp").framework_dir
AUDIOCPP_MODELS_DIR = component("speech/both/audiocpp").models_dir
AUDIOCPP_ROCM_DIR = AUDIOCPP_FRAMEWORK_DIR / "rocm"
AUDIOCPP_ROCM_BIN_DIR = AUDIOCPP_ROCM_DIR
AUDIOCPP_VULKAN_DIR = AUDIOCPP_FRAMEWORK_DIR / "vulkan"
AUDIOCPP_VULKAN_BIN_DIR = AUDIOCPP_VULKAN_DIR
AUDIOCPP_BIN_DIR = AUDIOCPP_VULKAN_BIN_DIR
AUDIOCPP_SERVER_EXE = AUDIOCPP_BIN_DIR / exe_name("audiocpp_server")

AVALON_FRAMEWORK_DIR = component("avalon").framework_dir
AVALON_BIN_DIR = AVALON_FRAMEWORK_DIR / "build" / "bin"
AVALON_SERVER_EXE = AVALON_BIN_DIR / exe_name("llama-server")
AVALON_MODELS_DIR = component("avalon").models_dir

STRATA_MODELS_DIR = component("strata").models_dir

KOBOLDCPP_FRAMEWORK_DIR = component("koboldcpp").framework_dir
KOBOLDCPP_EXE = KOBOLDCPP_FRAMEWORK_DIR / exe_name("koboldcpp-launcher")

LLAMACPP_FRAMEWORK_DIR = component("llamacpp").framework_dir
LLAMACPP_ROCM_LEMONADE_DIR = LLAMACPP_FRAMEWORK_DIR / "rocm-lemonade"
LLAMACPP_SPEECH_UI_DIR = LLAMACPP_FRAMEWORK_DIR / "speech-ui"
LLMS_MODELS_DIR = component("llamacpp").models_dir
LLMS_CODING_MODELS_DIR = LLMS_MODELS_DIR / "coding_models"
LLMS_MULTILINGUAL_MODELS_DIR = LLMS_MODELS_DIR / "multilingual_models"

SDCPP_FRAMEWORK_DIR = component("sdcpp").framework_dir
IMAGEGEN_MODELS_DIR = component("imagegen").models_dir
SDCPP_ROCM_DIR = SDCPP_FRAMEWORK_DIR / "rocm"
SDCPP_VULKAN_DIR = SDCPP_FRAMEWORK_DIR / "vulkan"
ROCM_DIST_DIR = platform_api.rocm_dist_dir(PLATFORM_DATA_DIR)
ROCM_SDK_BIN_DIR = ROCM_DIST_DIR / "bin"
VULKAN_SDK_DIR = platform_api.vulkan_sdk_dir(PLATFORM_DATA_DIR)
AMD_ROCM_PROGRAM_ROOT = platform_api.rocm_program_root()
