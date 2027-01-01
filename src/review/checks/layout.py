"""Check component ownership, install roots, root folders, folder naming and batch references."""

import ast
import re
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import launcher_speech as speech_cfg
from src.config import paths as config_paths
from src.config import project_config as project_cfg
from src.config.models import api as model_cfg
from src.download.frameworks import framework_catalog as update_config
from src.launchers.workbench import endpoints
from src.review.audit.inventory_code import empty_folders
from src.review.checks.layout_batch_rules import _batch_runner_issues
from src.review.checks.layout_index import index_issues
from src.review.checks.workbench.launch_ownership import launch_ownership_issues
from src.review.core.reuse import MAX_REPORTED
from src.shared.file_sets import maintained_files, tracked_files
from src.shared.io.paths import display_path
from src.shared.section_output import emit_capped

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
        if model.label != model.destination:
            issues.append(f"Model label does not equal its destination: {model.label}")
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
    for match in re.finditer(r"-m (src\.[A-Za-z_0-9.]+)", text):
        target = project_cfg.BASE_DIR / match.group(1).replace(".", "/")
        if not target.is_dir() and not target.with_suffix(".py").is_file():
            issues.append(f"{shown}:{_line_at(text, match.start())}: missing module {match.group(1)}")
    for match in re.finditer(r'%~dp0([^"%\r\n]+?\.bat)', text, re.I):
        if not (path.parent / match.group(1)).is_file():
            issues.append(f"{shown}:{_line_at(text, match.start())}: missing relative batch {match.group(1)}")
    if "from src.config import project_config as p" in text:
        for match in re.finditer(r"\bp\.([A-Z][A-Z_0-9]+)", text):
            if not hasattr(project_cfg, match.group(1)):
                issues.append(f"{shown}:{_line_at(text, match.start())}: missing project binding {match.group(1)}")
    return [*issues, *_bare_batch_issue(path, text)]


BIN_ROOT_BATCHES = frozenset({"launch_llamacpp_agent.bat", "launch_polystrata_agent.bat", "launch_nonlocal_agent.bat"})
SCRIPTS_ROOT_BATCHES = frozenset(
    {"update_all.bat", "update_frameworks.bat", "build_frameworks.bat", "land.bat", "_run.bat", "_root.bat"}
)
ROOT_BATCHES = BIN_ROOT_BATCHES | SCRIPTS_ROOT_BATCHES

OWNER_ROOTS = (
    project_cfg.CONFIG_DIR,
    project_cfg.SRC_DIR / "benchmarks",
    project_cfg.SRC_DIR / "launchers",
    project_cfg.SRC_DIR / "tools",
    project_cfg.SRC_DIR / "review",
    project_cfg.TEST_CASES_DIR,
    project_cfg.SRC_DIR / "download/frameworks",
    *(
        batch_root / target / role
        for batch_root in project_cfg.BATCH_DIRS
        for target in ("windows", "linux")
        for role in ("models", "checks", "benchmarks", "browser", "manage")
    ),
)


def _root_batch_issues(path: Path) -> list[str] | None:
    """Launcher and helper root entries live at the OS root of their own tree."""
    windows_roots = (
        (project_cfg.BIN_DIR / "windows", BIN_ROOT_BATCHES),
        (project_cfg.SCRIPTS_DIR / "windows", SCRIPTS_ROOT_BATCHES),
    )
    linux_roots = (
        (project_cfg.BIN_DIR / "linux", {name.removesuffix(".bat") + ".sh" for name in BIN_ROOT_BATCHES}),
        (project_cfg.SCRIPTS_DIR / "linux", {name.removesuffix(".bat") + ".sh" for name in SCRIPTS_ROOT_BATCHES}),
    )
    for folder, names in windows_roots:
        if path.parent == folder and path.suffix == ".bat":
            return [] if path.name in names else [f"Unexpected root batch: {path.name}"]
    for folder, names in linux_roots:
        if path.parent == folder and path.suffix == ".sh":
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
    if path.is_relative_to(project_cfg.CONFIG_DIR / "docs"):
        return True
    if path.is_relative_to(project_cfg.SRC_DIR / "review"):
        return True
    launcher_root = project_cfg.SRC_DIR / "launchers"
    return path.is_relative_to(launcher_root) and path.relative_to(launcher_root).parts[0] == "runtime"


def _owner_issue(path: Path) -> list[str]:
    """repository tools group by purpose, like the review tree: the module is the owner, not a component.

    routine batches may sit directly under an
    operation folder (flattened layout)
    """
    for root in OWNER_ROOTS:
        if not path.is_relative_to(root):
            continue
        if root == project_cfg.SRC_DIR / "benchmarks":
            return []
        if root == project_cfg.SRC_DIR / "tools":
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
    project_cfg.SRC_DIR: frozenset({"__init__.py", "README.md", "AGENTS.md", ".env", ".gitignore"}),
    project_cfg.BIN_DIR: frozenset({"README.md"}),
    project_cfg.SCRIPTS_DIR: frozenset({"README.md"}),
    project_cfg.BIN_DIR / "windows": BIN_ROOT_BATCHES,
    project_cfg.BIN_DIR / "linux": frozenset({name.removesuffix(".bat") + ".sh" for name in BIN_ROOT_BATCHES}),
    project_cfg.SCRIPTS_DIR / "windows": SCRIPTS_ROOT_BATCHES,
    project_cfg.SCRIPTS_DIR / "linux": frozenset({name.removesuffix(".bat") + ".sh" for name in SCRIPTS_ROOT_BATCHES}),
}

PLACEMENT_SUFFIXES: dict[Path, frozenset[str]] = {
    project_cfg.BASE_DIR / "docs": frozenset({".md"}),
    project_cfg.BASE_DIR / ".agents": frozenset({".md"}),
}

PLACEMENT_ROOTS: dict[Path, frozenset[str]] = {
    project_cfg.CONFIG_DIR: frozenset(
        {".py", ".md", ".json", ".patch", ".jinja", ".ini", ".txt", ".ts", ".yaml", ".kcpps"}
    ),
    project_cfg.SRC_DIR / "launchers": frozenset({".py", ".md", ".js", ".patch", ".diff", ".mjs"}),
    project_cfg.SRC_DIR / "tools": frozenset({".py", ".md", ".ps1"}),
    project_cfg.SRC_DIR / "review": frozenset({".py", ".md", ".bat", ".sh"}),
    project_cfg.SRC_DIR / "download": frozenset({".py", ".md"}),
    project_cfg.BIN_DIR: frozenset({".bat", ".md", ".sh", ".vbs"}),
    project_cfg.SCRIPTS_DIR: frozenset({".bat", ".md", ".sh"}),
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


AREA_ROOTS = (project_cfg.TEST_CASES_DIR, project_cfg.SRC_DIR / "benchmarks")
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
    project_cfg.SRC_DIR / "benchmarks",
    project_cfg.SRC_DIR / "config",
    project_cfg.SRC_DIR / "launchers",
    project_cfg.SRC_DIR / "download",
    project_cfg.SRC_DIR / "review",
    project_cfg.SRC_DIR / "tools",
    project_cfg.BIN_DIR,
    project_cfg.SCRIPTS_DIR,
    project_cfg.BASE_DIR / "docs",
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
    roots = (tests, workspace / "docs")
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
    """Every tracked batch or shell entry point lives under bin/ or scripts/."""
    issues = []
    for path in tracked_files() if files is None else files:
        if path.suffix not in {".bat", ".sh"} or any(path.is_relative_to(root) for root in project_cfg.BATCH_DIRS):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        issues.append(f"Batch outside the entry-point trees: {relative}")
    return issues


def _configured_batch_issues() -> list[str]:
    """Configured service launchers live under bin/."""
    issues = []
    for service_id, endpoint in endpoints.ALL_SERVICE_ENDPOINTS.items():
        if endpoint.launch.endswith(".bat") and not endpoint.launch.startswith("bin/"):
            issues.append(f"Configured batch outside bin/ for {service_id}: {endpoint.launch}")
    return issues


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


TRASH_OWNER = "src/config/trash.py"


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
        if relative == TRASH_OWNER or relative.startswith("src/tests/"):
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
        if path.suffix != ".py" or relative.startswith("src/tests/"):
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
        or path.startswith("src/config/")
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
