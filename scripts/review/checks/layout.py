"""Check component ownership, install roots, root folders, folder naming and batch references."""

import ast
import re
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import paths as config_paths
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.download.frameworks import framework_catalog as update_config
from scripts.launchers.workbench import endpoints
from scripts.review.audit.inventory_code import empty_folders
from scripts.review.checks.layout_index import index_issues
from scripts.review.checks.workbench.launch_ownership import launch_ownership_issues
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.file_sets import maintained_files, tracked_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped
from scripts.tools.maintenance.batch_commands import SPECIAL_BATCHES, WINDOWS_ONLY_BATCHES

LARGE_FILE_MIB = 50
BYTES_PER_MIB = 1024 * 1024


def _component_key_issues() -> list[str]:
    return [
        f"Invalid component key: {key}"
        for key, paths in project_cfg.COMPONENTS.items()
        if key != paths.key or not re.fullmatch(r"[a-z0-9_-]+(?:/[a-z0-9_-]+)*", key)
    ]


def _binding_issues() -> list[str]:
    return [
        f"{module.__name__}.{name} must be a Path"
        for module in (project_cfg, base_cfg, profile_cfg, speech_cfg)
        for name, value in vars(module).items()
        if name.isupper() and name.endswith("_DIR") and not isinstance(value, Path)
    ]


def _model_owner_issues() -> list[str]:
    issues = []
    for model in model_cfg.MODELS:
        if model.group not in project_cfg.COMPONENTS:
            issues.append(f"Unknown model owner: {model.group}")
            continue
        if not model.label.startswith(model.group + "/"):
            issues.append(f"Model label does not match its owner: {model.label}")
        if not model.path.is_relative_to(project_cfg.component(model.group).models_dir):
            issues.append(f"Model destination does not match its owner: {model.label}")
    return issues


def _updater_owner_issues() -> list[str]:
    return [
        f"Unknown updater owner: {tool.name}"
        for tool in update_config.TOOLS
        if not any(tool.name == key or tool.name.startswith(key + "/") for key in project_cfg.COMPONENTS)
    ]


def _retired_category_issues() -> list[str]:
    issues = []
    for key in ("regression", "harnesses", "models"):
        old = project_cfg.TEST_CASES_DIR / key
        if old.is_dir() and any(
            p.suffix in (".py", ".cjs", ".md") for p in old.rglob("*") if "__pycache__" not in p.parts
        ):
            issues.append(f"Retired test category still owns source: {old.relative_to(project_cfg.BASE_DIR)}")
    return issues


def _configuration_issues() -> list[str]:
    return [
        *_component_key_issues(),
        *_binding_issues(),
        *_model_owner_issues(),
        *_updater_owner_issues(),
        *_retired_category_issues(),
    ]


def _native_mapping_issues() -> list[str]:
    issues = []
    native = project_cfg.component("comfyui").config_dir / "extra_model_paths.yaml"
    match = re.search(r'^\s*base_path:\s*"([^"]+)"', config_paths.load_text(native), re.M)
    if not match or Path(match.group(1)) != project_cfg.component("videogen").models_dir:
        issues.append("Videogen native model mapping differs from COMPONENTS")
    return issues


BARE_BATCH = re.compile(r"^[\w.\\/ -]+\.bat$", re.IGNORECASE)
BATCH_COMMANDS = re.compile(r"^(?:call|start|cmd|explorer|if|for|echo|title|rem)\b", re.IGNORECASE)


def _line_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _bare_batch_issue(path: Path, text: str) -> list[str]:
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if BARE_BATCH.fullmatch(stripped) and not BATCH_COMMANDS.match(stripped):
            message = f"invoke `{stripped}` through `call` or `start`, or the parent never resumes"
            return [f"{display_path(path)}:{number}: {message}"]
    return []


def _batch_issues(path: Path, text: str) -> list[str]:
    issues = []
    shown = display_path(path)
    if text.startswith("\ufeff"):
        issues.append(f"{shown}:1: UTF-8 BOM; batch files cannot be parsed with a BOM prefix")
    for match in re.finditer(r"-m (scripts\.[A-Za-z_0-9.]+)", text):
        target = project_cfg.BASE_DIR / match.group(1).replace(".", "/")
        if not target.is_dir() and not target.with_suffix(".py").is_file():
            issues.append(f"{shown}:{_line_at(text, match.start())}: missing module {match.group(1)}")
    for match in re.finditer(r'%~dp0([^"%\r\n]+?\.bat)', text, re.I):
        if not (path.parent / match.group(1)).is_file():
            issues.append(f"{shown}:{_line_at(text, match.start())}: missing relative batch {match.group(1)}")
    if "from scripts.config import project_config as p" in text:
        for match in re.finditer(r"\bp\.([A-Z][A-Z_0-9]+)", text):
            if not hasattr(project_cfg, match.group(1)):
                issues.append(f"{shown}:{_line_at(text, match.start())}: missing project binding {match.group(1)}")
    return [*issues, *_bare_batch_issue(path, text)]


ROOT_BATCHES = frozenset(
    {
        "update_frameworks.bat",
        "build_frameworks.bat",
        "land.bat",
        "_run.bat",
        "_root.bat",
        "launch_llamacpp_pi_agent.bat",
        "launch_strata_pi_agent.bat",
        "launch_nonlocal_agent.bat",
    }
)

OWNER_ROOTS = (
    project_cfg.CONFIG_DIR,
    project_cfg.SCRIPTS_DIR / "benchmarks",
    project_cfg.SCRIPTS_DIR / "launchers",
    project_cfg.SCRIPTS_DIR / "tools",
    project_cfg.SCRIPTS_DIR / "review",
    project_cfg.TEST_CASES_DIR,
    project_cfg.SCRIPTS_DIR / "download/frameworks",
    *(
        project_cfg.BAT_DIR / target / role
        for target in ("windows", "linux")
        for role in ("models", "checks", "benchmarks", "browser", "manage")
    ),
)


def _root_batch_issues(path: Path) -> list[str] | None:
    """Updater, shutdown and coding-agent entry points live at the OS root of the bat tree."""
    if path.parent == project_cfg.BAT_DIR / "windows" and path.suffix == ".bat":
        return [] if path.name in ROOT_BATCHES else [f"Unexpected root batch: {path.name}"]
    if path.parent == project_cfg.BAT_DIR / "linux" and path.suffix == ".sh":
        names = {name.removesuffix(".bat") + ".sh" for name in ROOT_BATCHES}
        return [] if path.name in names else [f"Unexpected root batch: {path.name}"]
    return None


OS_AREA_SEGMENTS = frozenset({"windows", "linux"})


def _exempt_area(path: Path) -> bool:
    """the cross-component registry is a config API, and root config notes are shared policy.

    the review tree groups its checks by scope. The module is the owner, not a component
    OS-specific areas are explicit target areas, not component folders
    """
    if set(path.relative_to(project_cfg.BASE_DIR).parts) & OS_AREA_SEGMENTS:
        return True
    if path.is_relative_to(project_cfg.CONFIG_DIR / "models"):
        return True
    if path.is_relative_to(project_cfg.CONFIG_DIR / "notes"):
        return True
    if path.is_relative_to(project_cfg.SCRIPTS_DIR / "review"):
        return True
    launcher_root = project_cfg.SCRIPTS_DIR / "launchers"
    return path.is_relative_to(launcher_root) and path.relative_to(launcher_root).parts[0] == "runtime"


def _owner_issue(path: Path) -> list[str]:
    """repository tools group by purpose, like the review tree: the module is the owner, not a component.

    routine batches may sit directly under an
    operation folder (flattened layout)
    """
    for root in OWNER_ROOTS:
        if not path.is_relative_to(root):
            continue
        if root == project_cfg.SCRIPTS_DIR / "benchmarks":
            return []
        if root == project_cfg.SCRIPTS_DIR / "tools":
            return []
        parts = path.relative_to(root).parts
        if root == project_cfg.TEST_CASES_DIR and parts[0] in TEST_GROUPS:
            return []
        if len(parts) == 1:
            return []
        owner = "/".join(parts[:-1])
        registered = any(
            owner == key or owner.startswith(key + "/") or key.startswith(owner + "/") for key in project_cfg.COMPONENTS
        )
        if registered:
            return []
        return [f"Unregistered component folder: {path.relative_to(project_cfg.BASE_DIR)}"]
    return []


PLACEMENT_NAMES: dict[Path, frozenset[str]] = {
    project_cfg.BASE_DIR: frozenset(
        {
            "README.md",
            "AGENTS.md",
            ".gitignore",
            ".gitattributes",
            ".codespell-ignore.txt",
            ".pre-commit-config.yaml",
            "pyproject.toml",
            "uv.lock",
            "tsconfig.json",
            "bunfig.toml",
        }
    ),
    project_cfg.SCRIPTS_DIR: frozenset({"__init__.py", "README.md", "AGENTS.md", ".env", ".gitignore"}),
    project_cfg.BAT_DIR: frozenset({"README.md", "GENERATED-BATCHES.md"}),
    project_cfg.BAT_DIR / "windows": ROOT_BATCHES,
    project_cfg.BAT_DIR / "linux": frozenset({name.removesuffix(".bat") + ".sh" for name in ROOT_BATCHES}),
}

PLACEMENT_SUFFIXES: dict[Path, frozenset[str]] = {
    project_cfg.BASE_DIR / "notes": frozenset({".md"}),
    project_cfg.BASE_DIR / ".agents": frozenset({".md"}),
}

PLACEMENT_ROOTS: dict[Path, frozenset[str]] = {
    project_cfg.CONFIG_DIR: frozenset(
        {".py", ".md", ".json", ".patch", ".jinja", ".ini", ".txt", ".ts", ".yaml", ".kcpps"}
    ),
    project_cfg.SCRIPTS_DIR / "launchers": frozenset({".py", ".md", ".js", ".patch", ".diff", ".mjs"}),
    project_cfg.SCRIPTS_DIR / "tools": frozenset({".py", ".md", ".ps1"}),
    project_cfg.SCRIPTS_DIR / "review": frozenset({".py", ".md", ".bat", ".sh"}),
    project_cfg.SCRIPTS_DIR / "download": frozenset({".py", ".md"}),
    project_cfg.BAT_DIR: frozenset({".bat", ".md", ".sh"}),
}


def _folder_label(folder: Path) -> str:
    if folder == project_cfg.BASE_DIR:
        return "the workspace root"
    return folder.relative_to(project_cfg.BASE_DIR).as_posix()


def _placement_issues(path: Path) -> list[str] | None:
    """A folder accepts only the files its role allows, at any depth below that role."""
    label = _folder_label(path.parent)
    names = PLACEMENT_NAMES.get(path.parent)
    if names is not None and path.name not in names:
        return [f"File has no place in {label}: {path.name}"]
    suffixes = PLACEMENT_SUFFIXES.get(path.parent)
    if suffixes is not None and path.suffix not in suffixes:
        return [f"File has no place in {label}: {path.name}"]
    for root, allowed in PLACEMENT_ROOTS.items():
        if path.is_relative_to(root) and path.suffix not in allowed:
            return [f"File has no place in {label}: {path.name}"]
    return None


def _owner_issues(path: Path) -> list[str]:
    root_batch = _root_batch_issues(path)
    if root_batch is not None:
        return root_batch
    if _exempt_area(path):
        return []
    return _owner_issue(path)


AREA_ROOTS = (project_cfg.TEST_CASES_DIR, project_cfg.SCRIPTS_DIR / "benchmarks")
TEST_GROUPS = {"media_inputs", "review", "suites", "probes"}
VAGUE_AREAS = {"llm", "media", "tts", "misc", "stuff", "temp", "utils", "data", "models", "tests"}
VAGUE_ANYWHERE = {"misc", "stuff", "temp", "tmp", "utils", "other", "new", "old"}
NAME_SKIP = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "state",
    "output",
    "old",
    "retired",
    "comfyui-archive",
    "shared",
}
NAMING_ROOTS = (
    project_cfg.TEST_CASES_DIR,
    project_cfg.SCRIPTS_DIR / "benchmarks",
    project_cfg.SCRIPTS_DIR / "config",
    project_cfg.SCRIPTS_DIR / "launchers",
    project_cfg.SCRIPTS_DIR / "download",
    project_cfg.SCRIPTS_DIR / "review",
    project_cfg.SCRIPTS_DIR / "tools",
    project_cfg.BAT_DIR,
    project_cfg.BASE_DIR / "notes",
    project_cfg.BASE_DIR / ".agents",
)


def _folder_name_issues(folder: Path, root: Path, where: str, skills: bool) -> list[str]:
    """Agent Skills requires lowercase letters, digits and hyphens."""
    issues = []
    if folder.name in VAGUE_ANYWHERE or (root in AREA_ROOTS and folder.name in VAGUE_AREAS):
        issues.append(f"Folder name states neither workload nor engine: {where}")
    pattern = r"[a-z0-9][a-z0-9-]*" if skills else r"[a-z][a-z0-9_]*"
    if not re.fullmatch(pattern, folder.name):
        issues.append(f"Folder name breaks the {pattern} convention: {where}")
    return issues


def _root_naming_issues(root: Path) -> list[str]:
    skills = root.name == "skills" and root.parent.name == ".agents"
    issues = []
    for folder in sorted(path for path in root.iterdir() if path.is_dir() and path.name not in NAME_SKIP):
        if folder.name.startswith("."):
            continue
        where = folder.relative_to(project_cfg.BASE_DIR).as_posix()
        groups = (
            [path for path in folder.iterdir() if path.is_dir() and path.name not in NAME_SKIP]
            if folder.name == "media_inputs"
            else [folder]
        )
        for group in groups:
            issues.extend(_folder_name_issues(group, root, where, skills))
    return issues


def _duplicate_area_issues() -> list[str]:
    issues = []
    for root in AREA_ROOTS:
        media_inputs = root / "media_inputs"
        if not media_inputs.is_dir():
            continue
        nested = {path.name for path in media_inputs.iterdir() if path.is_dir()}
        siblings = {
            path.name for path in root.iterdir() if path.is_dir() and path.name not in NAME_SKIP | {"media_inputs"}
        }
        issues.extend(
            f"Area sits both at the root and under media_inputs/: {name}" for name in sorted(nested & siblings)
        )
    return issues


def _naming_issues() -> list[str]:
    """Folder names across the workspace: lowercase snake_case, meaningful, and never duplicated by placement."""
    issues: list[str] = []
    for root in NAMING_ROOTS:
        if root.is_dir():
            issues.extend(_root_naming_issues(root))
    issues.extend(_duplicate_area_issues())
    return issues


def _policy_limit_issues() -> list[str]:
    """The documented complexity limit must match the configured one."""
    payload = tomllib.loads((project_cfg.BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    limit = payload.get("tool", {}).get("ruff", {}).get("lint", {}).get("mccabe", {}).get("max-complexity")
    rules = (project_cfg.AGENTS_RULES_DIR / "CODE.md").read_text(encoding="utf-8-sig")
    stated = re.search(r"[Mm]cCabe[^.\n]{0,20}?(\d+)", rules)
    if limit is None:
        return ["pyproject.toml has no McCabe limit"]
    if stated is None:
        return ["CODE.md does not state the McCabe limit"]
    if int(stated.group(1)) != int(limit):
        return [f"CODE.md states McCabe {stated.group(1)} but pyproject configures {limit}"]
    return []


def _empty_folder_issues(base: Path | None = None, tests_dir: Path | None = None) -> list[str]:
    """Folders holding no files at all, over the tests and notes trees where folders are authored."""
    workspace = project_cfg.BASE_DIR if base is None else base
    tests = project_cfg.TESTS_DIR if tests_dir is None else tests_dir
    roots = (tests, workspace / "notes")
    return [f"Empty folder: {folder.relative_to(workspace).as_posix()}" for folder in empty_folders(roots)]


def _empty_shell_issues(files: Sequence[Path] | None = None) -> list[str]:
    """A package that holds nothing but an empty __init__.py is a placeholder, not an owner."""
    issues: list[str] = _empty_folder_issues()
    paths = tracked_files() if files is None else files
    for folder in sorted({path.parent for path in paths}):
        if not folder.is_dir():
            continue
        entries = [entry for entry in folder.iterdir() if entry.is_file()]
        subfolders = [entry for entry in folder.iterdir() if entry.is_dir() and entry.name != "__pycache__"]
        if subfolders or not entries:
            continue
        if all(entry.name == "__init__.py" and entry.stat().st_size == 0 for entry in entries):
            issues.append(f"Empty package shell: {_folder_label(folder)}")
    return issues


def _batch_placement_issues(files: Sequence[Path] | None = None) -> list[str]:
    """Every tracked batch or shell entry point lives under the bat entry-point tree."""
    issues = []
    for path in tracked_files() if files is None else files:
        if path.suffix not in {".bat", ".sh"} or path.is_relative_to(project_cfg.BAT_DIR):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        issues.append(f"Batch outside the entry-point tree: {relative}")
    return issues


def _configured_batch_issues() -> list[str]:
    """Configured service launchers also live under bat/."""
    issues = []
    for service_id, endpoint in endpoints.ALL_SERVICE_ENDPOINTS.items():
        if endpoint.launch.endswith(".bat") and not endpoint.launch.startswith("bat/"):
            issues.append(f"Configured batch outside bat/ for {service_id}: {endpoint.launch}")
    return issues


RUNNER_CALL = re.compile(r'call\s+"%~dp0[^"]*_run\.bat"', re.IGNORECASE)
VENV_PYTHON = re.compile(r"\.venv[\\/](?:Scripts[\\/]python\.exe|bin[\\/]python)", re.IGNORECASE)
COMMENT_LINE = re.compile(r"^\s*(?:rem\b|::)", re.IGNORECASE)
ROOT_CHECK_OWNER = "bat/windows/_root.bat"
ROOT_CHECK_CALL = re.compile(r"_root\.bat", re.IGNORECASE)
REACHES_ROOT_CHECK = re.compile(r"_run\.bat|comfyui_bootstrap\.bat", re.IGNORECASE)


def _executed_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not COMMENT_LINE.match(line))


def _batch_delegates(relative: str) -> bool:
    path = project_cfg.BASE_DIR / relative
    return bool(RUNNER_CALL.search(_executed_lines(path.read_text(encoding="utf-8-sig"))))


def _batch_runs_alone() -> frozenset[str]:
    """Hand-written batches and root runners that do not delegate to _run.bat."""
    windows = project_cfg.BAT_DIR / "windows"
    candidates = {f"bat/windows/{name}.bat" for name in SPECIAL_BATCHES}
    candidates.update(path.relative_to(project_cfg.BASE_DIR).as_posix() for path in windows.glob("_*.bat"))
    return frozenset(
        relative
        for relative in candidates
        if (project_cfg.BASE_DIR / relative).is_file() and not _batch_delegates(relative)
    )


BATCH_RUNS_ALONE = _batch_runs_alone()


BARE_PAUSE = re.compile(r"^pause\b", re.IGNORECASE)
PAUSE_HELPER = "scripts.shared.batch_pause"
WINDOWS_ONLY_FILES = frozenset(
    f"bat/{folder}/{name}{suffix}"
    for name in WINDOWS_ONLY_BATCHES
    for folder, suffix in (("windows", ".bat"), ("linux", ".sh"))
)


def _batch_pause_issue(relative: str, text: str) -> list[str]:
    """A batch waits for Enter through the shared pause settings, never with a bare pause."""
    if relative in WINDOWS_ONLY_FILES:
        return []
    for line in text.splitlines():
        if not COMMENT_LINE.match(line) and BARE_PAUSE.match(line.strip()):
            return [f"Batch pauses without the shared pause settings: {relative}"]
    if relative == "bat/windows/_run.bat" and PAUSE_HELPER not in text:
        return [f"Batch runner must use {PAUSE_HELPER}: {relative}"]
    return []


def _shell_wait_issue(relative: str, text: str) -> list[str]:
    """A shell wrapper waits for Enter through the shared pause settings."""
    if relative in WINDOWS_ONLY_FILES or 'exec "' in text:
        return []
    if PAUSE_HELPER not in text:
        return [f"Shell wrapper must use {PAUSE_HELPER}: {relative}"]
    return []


def _batch_runner_issues() -> list[str]:
    """A batch sets RUN_MODULE and calls the runner. It never repeats what the runner covers."""
    issues = []
    for path in tracked_files():
        if path.suffix != ".bat" or not path.is_relative_to(project_cfg.BAT_DIR):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        issues += _batch_runner_issue(relative, text)
        issues += _root_check_issue(relative, text)
        issues += _shell_mirror_issue(path, relative, text)
        issues += _batch_pause_issue(relative, text)
    for path in tracked_files():
        if path.suffix != ".sh" or not path.is_relative_to(project_cfg.BAT_DIR / "linux"):
            continue
        if path.name.startswith("_") and path.name != "_run.sh":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        issues += _shell_wait_issue(relative, path.read_text(encoding="utf-8"))
    return issues


def _batch_runner_issue(relative: str, text: str) -> list[str]:
    if relative in BATCH_RUNS_ALONE:
        return []
    executed = _executed_lines(text)
    if not RUNNER_CALL.search(executed):
        return [f"Batch hands no run to _run.bat: {relative}"]
    if VENV_PYTHON.search(executed):
        return [f"Batch runs the venv python itself instead of only _run.bat: {relative}"]
    return []


RUN_MODULE_VALUE = re.compile(r'RUN_MODULE="?([A-Za-z_][\w.]*(?:[ \t]+[^\s"]+)*)"?', re.MULTILINE)


def _shell_mirror_issue(path: Path, relative: str, text: str) -> list[str]:
    """The Linux shell mirror exists and names the same RUN_MODULE as its Windows batch."""
    if relative in WINDOWS_ONLY_FILES:
        return []
    parts = relative.split("/")
    if parts[:2] == ["bat", "windows"]:
        mirror = (
            path.parents[len(parts) - 1] / "bat" / "linux" / "/".join(parts[2:]).removesuffix(".bat")
        ).with_suffix(".sh")
    else:
        mirror = path.with_suffix(".sh")
    if not mirror.is_file():
        return [f"Batch has no shell mirror: {relative}"]
    expected = RUN_MODULE_VALUE.search(text)
    if expected is None:
        return []
    actual = RUN_MODULE_VALUE.search(mirror.read_text(encoding="utf-8"))
    if actual is None or actual.group(1).strip() != expected.group(1).strip():
        return [f"Shell mirror RUN_MODULE differs from its batch: {relative}"]
    return []


def _root_check_issue(relative: str, text: str) -> list[str]:
    """A batch that skips the runner and the bootstrap must call the shared root check itself."""
    if relative == ROOT_CHECK_OWNER or ROOT_CHECK_CALL.search(_executed_lines(text)):
        return []
    if REACHES_ROOT_CHECK.search(_executed_lines(text)):
        return []
    return [f"Batch neither calls _run.bat nor bat/windows/_root.bat, so it never checks its root: {relative}"]


def _tracked_placement_issues(files: Sequence[Path] | None = None) -> list[str]:
    """Every tracked file directly inside a high-level folder, whatever its type."""

    issues: list[str] = []
    for entry in tracked_files() if files is None else files:
        if entry.parent in PLACEMENT_NAMES or entry.parent in PLACEMENT_SUFFIXES:
            issues += _placement_issues(entry) or []
    return issues


def _symlink_issues() -> list[str]:
    """No tracked path may be a symlink: a shortcut carries a machine path and a clone cannot follow it.

    Git stores a symlink as its target text, so a link to `C:/...` commits the path itself. The blob is
    small, which is why the large-file rule never sees it. A directory junction is worse: git records it
    as a plain folder and copies whatever it pointed at.
    """
    issues: list[str] = []
    for path in tracked_files():
        if path.is_symlink():
            target = path.readlink() if hasattr(path, "readlink") else ""
            issues.append(f"Tracked symlink: {_folder_label(path)} points at {str(target)[:120]}")
    return issues


def _large_file_issues(limit_mib: int | None = None, *, paths: list[Path] | None = None) -> list[str]:
    """A tracked file past the host's per-file cap is refused at push, after the work is committed.

    The limit sits below that cap, so the file has room to become a release asset or go to trash instead of
    being discovered by a remote refusal.
    """
    limit = LARGE_FILE_MIB if limit_mib is None else limit_mib
    issues: list[str] = []
    for path in tracked_files() if paths is None else paths:
        try:
            size_mib = path.stat().st_size / BYTES_PER_MIB
        except OSError:
            continue
        if size_mib > limit:
            issues.append(f"Tracked file over {limit} MiB: {_folder_label(path)} at {size_mib:.1f} MiB")
    return issues


TRASH_OWNER = "scripts/config/trash.py"


def _trash_path_issues(files: Sequence[Path] | None = None) -> list[str]:
    """The trash folder's path is built in one place, so its retention rule has one owner too.

    A second module that joins a `trash` segment can delete or prune what the owner decides to keep. Both
    owners then need the same edit, and the one nobody remembers is the one that loses data.
    a fixture builds its own `trash` folder inside a temporary root, which is not this workspace's
    """
    issues: list[str] = []
    for path in maintained_files() if files is None else files:
        if path.suffix != ".py":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        if relative == TRASH_OWNER or relative.startswith("scripts/tests/"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.BinOp) or not isinstance(node.op, ast.Div):
                continue
            side = node.right
            if isinstance(side, ast.Constant) and side.value == "trash":
                issues.append(f"{relative}:{node.lineno}: joins a 'trash' path; import {TRASH_OWNER}")
    return issues


WRITE_METHODS = frozenset({"write_text", "write_bytes", "touch", "replace", "rename", "copy", "copyfile"})
WRITE_MODES = frozenset({"w", "a", "x", "+"})


def _names_from_file(tree: ast.AST) -> set[str]:
    """Module-level names bound to a path assembled statically from this file's own location.

    A runtime folder such as `BenchmarkPaths(__file__).new_run()` names the benchmark and lives under
    `runs/`, so it is not tainted. Only `NAME = <module path> / "literal"` is, which is a path that
    places output in the source tree beside the module.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign | ast.AnnAssign) or node.value is None:
            continue
        if not _static_from_file(node.value, names):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names.update(target.id for target in targets if isinstance(target, ast.Name))
    return names


def _contains_file(node: ast.AST) -> bool:
    """Whether this expression reads `__file__`, following calls and attributes structurally."""
    if isinstance(node, ast.Name):
        return node.id == "__file__"
    if isinstance(node, ast.BinOp):
        return _contains_file(node.left) or _contains_file(node.right)
    if isinstance(node, ast.Call):
        return _contains_file(node.func) or any(_contains_file(arg) for arg in node.args)
    if isinstance(node, ast.Attribute):
        return _contains_file(node.value)
    return False


def _static_from_file(node: ast.AST, names: set[str]) -> bool:
    """Whether this is a static path: a literal segment joined onto the module location."""
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        literal = isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)
        return literal and (_contains_file(node.left) or _static_from_file(node.left, names))
    return False


def _is_write(node: ast.Call) -> bool:
    """Whether this call writes, rather than reads, the path it is given."""
    function = node.func
    if not isinstance(function, ast.Attribute):
        return False
    if function.attr in WRITE_METHODS - {"replace", "rename"}:
        return True
    if function.attr in {"replace", "rename"}:
        return bool(node.args)
    if function.attr != "open":
        return False
    modes = [arg.value for arg in node.args[0:1] if isinstance(arg, ast.Constant)]
    modes += [item.value.value for item in node.keywords if item.arg == "mode" and isinstance(item.value, ast.Constant)]
    return any(isinstance(mode, str) and any(flag in mode for flag in WRITE_MODES) for mode in modes)


def _write_target(node: ast.Call) -> ast.AST | None:
    """The expression naming what this call writes to, or None when it is not a write."""
    if not _is_write(node):
        return None
    function = node.func
    if isinstance(function, ast.Attribute) and function.attr == "open":
        return function.value
    if isinstance(function, ast.Attribute) and function.attr in {"replace", "rename"}:
        return node.args[0] if node.args else None
    return function.value if isinstance(function, ast.Attribute) else None


def _derived_from_file(target: ast.AST, names: set[str]) -> bool:
    """Whether this write target is a static path built from this module's own location."""
    if isinstance(target, ast.Name):
        return target.id in names
    return _static_from_file(target, names) or (
        _contains_file(target) and any(_static_from_file(item, names) for item in ast.walk(target))
    )


def _write_target_issues(*, paths: list[Path] | None = None, root: Path | None = None) -> list[str]:
    """A write target is a `project_config` constant, never built from this file's own location.

    `Path(__file__).parent / "tests/notes/page.md"` is relative to the module, so the write lands in the
    module's own folder while the tracked copy is never updated. The write still succeeds, so no error
    follows. A page is the usual victim and any output shares the fault, so the rule reads write targets:
    `write_text`, `write_bytes`, `touch`, `open(..., "w")` and the `replace`/`rename` destination.
    """
    base = project_cfg.BASE_DIR if root is None else root
    issues: list[str] = []
    for path in maintained_files() if paths is None else paths:
        try:
            relative = path.relative_to(base).as_posix()
        except ValueError:
            relative = path.as_posix()
        if path.suffix != ".py" or relative.startswith("scripts/tests/"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        names = _names_from_file(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = _write_target(node)
            if target is not None and _derived_from_file(target, names):
                issues.append(
                    f"{relative}:{node.lineno}: writes to a path built from __file__; use a project_config constant"
                )
    return issues


@dataclass(frozen=True)
class ScopedSeams:
    main: Callable[[], int] | None = None
    owner: Callable[[Path], list[str]] | None = None
    index: Callable[..., list[str]] | None = None


def scoped(paths: list[str], *, seams: ScopedSeams | None = None) -> int:
    """Commit-level layout: per-file checks for the change, full audit when structure moved.

    Folder caps, naming, and placement of unchanged files cannot newly fail from a content edit, so
    they wait for push. A config, root, added, or deleted path can move those invariants, so it
    takes the full audit here.
    """
    active = ScopedSeams() if seams is None else seams
    run_main = main if active.main is None else active.main
    run_owner = _owner_issues if active.owner is None else active.owner
    run_index = index_issues if active.index is None else active.index
    base = project_cfg.BASE_DIR
    structural = not paths or any(
        Path(path).parent == Path(".")
        or path.startswith("scripts/config/")
        or path in {"pyproject.toml", ".gitattributes", ".agents/rules/FOLDERS.md"}
        or not (base / path).is_file()
        for path in paths
    )
    if structural:
        return run_main()
    files = [base / path for path in paths if (base / path).is_file()]
    issues: list[str] = []
    for path in files:
        issues += run_owner(path)
        if path.suffix == ".bat":
            issues += _batch_issues(path, path.read_text(encoding="utf-8-sig"))
    py_paths = [path.relative_to(base).as_posix() for path in files if path.suffix == ".py"]
    issues += run_index(paths=py_paths)
    issues += launch_ownership_issues(paths)
    emit_capped(issues, MAX_REPORTED)
    print(f"[{'FAIL' if issues else 'OK'}] Layout: {len(files)} changed file(s), {len(issues)} issues")
    return int(bool(issues))


def main() -> int:
    files = maintained_files()
    issues = (
        _configuration_issues()
        + _native_mapping_issues()
        + _naming_issues()
        + _policy_limit_issues()
        + _tracked_placement_issues()
        + _batch_placement_issues()
        + _configured_batch_issues()
        + _batch_runner_issues()
        + launch_ownership_issues()
        + _large_file_issues()
        + _trash_path_issues()
        + _write_target_issues()
        + _symlink_issues()
        + index_issues()
    )
    for path in files:
        issues += _owner_issues(path)
        if path.suffix == ".bat":
            issues += _batch_issues(path, path.read_text(encoding="utf-8-sig"))
    emit_capped(issues, MAX_REPORTED)
    print(f"[{'FAIL' if issues else 'OK'}] Layout: {len(files)} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
