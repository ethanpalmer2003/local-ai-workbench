"""Check component ownership, install roots, root folders, folder naming and batch references."""

import ast
import re
import subprocess
import tomllib
from pathlib import Path

from scripts.config import paths as config_paths
from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.download.frameworks import framework_catalog as update_config
from scripts.launchers import launcher_config as cfg
from scripts.review.reuse import MAX_REPORTED
from scripts.shared.file_sets import maintained_files, tracked_files

# the host refuses a file past 100 MiB, so this sits below it and leaves room to act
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
        for module in (project_cfg, cfg)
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


def configuration_issues() -> list[str]:
    return [
        *_component_key_issues(),
        *_binding_issues(),
        *_model_owner_issues(),
        *_updater_owner_issues(),
        *_retired_category_issues(),
    ]


def native_mapping_issues() -> list[str]:
    issues = []
    native = project_cfg.component("comfyui").config_dir / "extra_model_paths.yaml"
    match = re.search(r'^\s*base_path:\s*"([^"]+)"', config_paths.load_text(native), re.M)
    if not match or Path(match.group(1)) != project_cfg.component("comfyui").models_dir:
        issues.append("ComfyUI native model mapping differs from COMPONENTS")
    return issues


BARE_BATCH = re.compile(r"^[\w.\\/ -]+\.bat$", re.IGNORECASE)
BATCH_COMMANDS = re.compile(r"^(?:call|start|cmd|explorer|if|for|echo|title|rem)\b", re.IGNORECASE)


def _bare_batch_issue(path: Path, text: str) -> list[str]:
    for line in text.splitlines():
        stripped = line.strip()
        if BARE_BATCH.fullmatch(stripped) and not BATCH_COMMANDS.match(stripped):
            return [f"{path.name}: invoke `{stripped}` through `call` or `start`, or the parent never resumes"]
    return []


def batch_issues(path: Path, text: str) -> list[str]:
    issues = []
    if text.startswith("\ufeff"):
        issues.append(f"{path.name}: UTF-8 BOM; cmd.exe cannot parse a BOM-prefixed batch file")
    for match in re.finditer(r"-m (scripts\.[A-Za-z_0-9.]+)", text):
        target = project_cfg.BASE_DIR / match.group(1).replace(".", "/")
        if not target.is_dir() and not target.with_suffix(".py").is_file():
            issues.append(f"{path.name}: missing module {match.group(1)}")
    for match in re.finditer(r'%~dp0([^"%\r\n]+?\.bat)', text, re.I):
        if not (path.parent / match.group(1)).is_file():
            issues.append(f"{path.name}: missing relative batch {match.group(1)}")
    if "from scripts.config import project_config as p" in text:
        for match in re.finditer(r"\bp\.([A-Z][A-Z_0-9]+)", text):
            if not hasattr(project_cfg, match.group(1)):
                issues.append(f"{path.name}: missing project binding {match.group(1)}")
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
    }
)
# root folders that hold runtime data or tool state live in scripts/review/local_state.py

OWNER_ROOTS = (
    project_cfg.CONFIG_DIR,
    project_cfg.SCRIPTS_DIR / "benchmarks",
    project_cfg.SCRIPTS_DIR / "launchers",
    project_cfg.SCRIPTS_DIR / "tools",
    project_cfg.SCRIPTS_DIR / "review",
    project_cfg.TEST_CASES_DIR,
    project_cfg.TESTS_DIR / "ui",
    project_cfg.SCRIPTS_DIR / "download/frameworks",
    *(
        project_cfg.BAT_DIR / role
        for role in ("launchers", "services", "maintenance", "models", "checks", "benchmarks", "browser", "manage")
    ),
)


def _root_batch_issues(path: Path) -> list[str] | None:
    """Updater, shutdown and coding-agent entry points may live at the bat root."""
    if not (path.parent == project_cfg.BAT_DIR and path.suffix == ".bat"):
        return None
    return [] if path.name in ROOT_BATCHES else [f"Unexpected root batch: {path.name}"]


def _exempt_area(path: Path) -> bool:
    # the cross-component registry is a config API, and root config notes are shared policy
    if path.is_relative_to(project_cfg.CONFIG_DIR / "models"):
        return True
    if path.is_relative_to(project_cfg.CONFIG_DIR / "notes"):
        return True
    # the review tree groups its checks by scope. The module is the owner, not a component
    if path.is_relative_to(project_cfg.SCRIPTS_DIR / "review"):
        return True
    launcher_root = project_cfg.SCRIPTS_DIR / "launchers"
    return path.is_relative_to(launcher_root) and path.relative_to(launcher_root).parts[0] == "runtime"


def _owner_issue(path: Path) -> list[str]:
    for root in OWNER_ROOTS:
        if not path.is_relative_to(root):
            continue
        if root == project_cfg.SCRIPTS_DIR / "benchmarks":
            return []
        # repository tools group by purpose, like the review tree: the module is the owner, not a component
        if root == project_cfg.SCRIPTS_DIR / "tools":
            return []
        parts = path.relative_to(root).parts
        if root == project_cfg.TEST_CASES_DIR and parts[0] in TEST_GROUPS:
            return []
        if len(parts) == 1:
            # routine batches may sit directly under an operation folder (flattened layout)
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
        }
    ),
    project_cfg.SCRIPTS_DIR: frozenset({"__init__.py", "README.md", "AGENTS.md", ".env", ".gitignore"}),
    project_cfg.BAT_DIR: frozenset(
        ROOT_BATCHES
        | {name.removesuffix(".bat") + ".sh" for name in ROOT_BATCHES}
        | {"README.md", "GENERATED-BATCHES.md"}
    ),
}

PLACEMENT_SUFFIXES: dict[Path, frozenset[str]] = {
    project_cfg.BASE_DIR / "notes": frozenset({".md"}),
    project_cfg.BASE_DIR / ".agents": frozenset({".md"}),
}

# role trees apply to every folder inside them, not only their root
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


def folder_label(folder: Path) -> str:
    if folder == project_cfg.BASE_DIR:
        return "the workspace root"
    return folder.relative_to(project_cfg.BASE_DIR).as_posix()


def _placement_issues(path: Path) -> list[str] | None:
    """A folder accepts only the files its role allows, at any depth below that role."""
    label = folder_label(path.parent)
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


def owner_issues(path: Path) -> list[str]:
    root_batch = _root_batch_issues(path)
    if root_batch is not None:
        return root_batch
    if _exempt_area(path):
        return []
    return _owner_issue(path)


AREA_ROOTS = (project_cfg.TEST_CASES_DIR, project_cfg.SCRIPTS_DIR / "benchmarks")
# test areas group by purpose rather than by component: media inputs, repository review, suite entry points
TEST_GROUPS = {"media_inputs", "review", "suites", "probes"}
# names a future sweep must find stay specific, so the generic word is refused as an area
VAGUE_AREAS = {"llm", "media", "speech", "tts", "misc", "stuff", "temp", "utils", "data", "models", "tests"}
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
    issues = []
    if folder.name in VAGUE_ANYWHERE or (root in AREA_ROOTS and folder.name in VAGUE_AREAS):
        issues.append(f"Folder name states neither workload nor engine: {where}")
    # Agent Skills requires lowercase letters, digits and hyphens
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


def naming_issues() -> list[str]:
    """Folder names across the workspace: lowercase snake_case, meaningful, and never duplicated by placement."""
    issues: list[str] = []
    for root in NAMING_ROOTS:
        if root.is_dir():
            issues.extend(_root_naming_issues(root))
    issues.extend(_duplicate_area_issues())
    return issues


def policy_limit_issues() -> list[str]:
    """The documented complexity limit must match the configured one."""
    payload = tomllib.loads((project_cfg.BASE_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    limit = payload.get("tool", {}).get("ruff", {}).get("lint", {}).get("mccabe", {}).get("max-complexity")
    rules = (project_cfg.BASE_DIR / ".agents" / "CODE.md").read_text(encoding="utf-8-sig")
    stated = re.search(r"[Mm]cCabe[^.\n]{0,20}?(\d+)", rules)
    if limit is None:
        return ["pyproject.toml has no McCabe limit"]
    if stated is None:
        return ["CODE.md does not state the McCabe limit"]
    if int(stated.group(1)) != int(limit):
        return [f"CODE.md states McCabe {stated.group(1)} but pyproject configures {limit}"]
    return []


def _empty_folder_issues() -> list[str]:
    """Folders holding no files at all.

    Git never tracks them, so one in the source tree is a leftover a move or cleanup forgot.
    Scoped to the tests and notes trees, where folders are authored rather than runtime-created.
    """
    issues: list[str] = []
    for root in (project_cfg.TESTS_DIR, project_cfg.BASE_DIR / "notes"):
        if not root.is_dir():
            continue
        for folder in sorted(root.rglob("*")):
            if not folder.is_dir() or "__pycache__" in folder.parts:
                continue
            if not any(item.is_file() for item in folder.rglob("*")):
                issues.append(f"Empty folder: {folder.relative_to(project_cfg.BASE_DIR).as_posix()}")
    return issues


def empty_shell_issues() -> list[str]:
    """A package that holds nothing but an empty __init__.py is a placeholder, not an owner."""
    issues: list[str] = _empty_folder_issues()
    for folder in sorted({path.parent for path in tracked_files()}):
        if not folder.is_dir():
            continue
        entries = [entry for entry in folder.iterdir() if entry.is_file()]
        subfolders = [entry for entry in folder.iterdir() if entry.is_dir() and entry.name != "__pycache__"]
        if subfolders or not entries:
            continue
        if all(entry.name == "__init__.py" and entry.stat().st_size == 0 for entry in entries):
            issues.append(f"Empty package shell: {folder_label(folder)}")
    return issues


# every batch lives in the entry-point tree. These two wrappers sit beside the review guide that owns them
BATCH_WRAPPERS = ("scripts/review/check_repo.bat", "scripts/review/format_py.bat")


def batch_placement_issues() -> list[str]:
    """A batch outside the entry-point tree is only one of the wrappers its own guide links."""
    issues = []
    for path in tracked_files():
        if path.suffix != ".bat" or path.is_relative_to(project_cfg.BAT_DIR):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        if relative not in BATCH_WRAPPERS:
            issues.append(f"Batch outside the entry-point tree: {relative}")
    return issues


# every batch in the entry-point tree hands its run to the shared runner, which owns the venv path,
#   working directory, title, pause and exit code. These five start something the runner cannot:
#   the runner itself, the shared root check it calls, the environment it installs into, and ComfyUI's
#   own interpreter.
BATCH_RUNS_ALONE = frozenset(
    {
        "bat/_run.bat",
        "bat/_root.bat",
        "bat/models/sync_python_env.bat",
        "bat/browser/comfyui/comfyui_bootstrap.bat",
        "bat/browser/comfyui/launch_comfyui.bat",
    }
)
RUNNER_CALL = re.compile(r'call\s+"%~dp0[^"]*_run\.bat"', re.IGNORECASE)
VENV_PYTHON = re.compile(r"\.venv[\\/](?:Scripts[\\/]python\.exe|bin[\\/]python)", re.IGNORECASE)
COMMENT_LINE = re.compile(r"^\s*(?:rem\b|::)", re.IGNORECASE)
# every batch resolves its root through one check. The runner and the ComfyUI bootstrap already call
#   it, so a batch only needs to name the check when it skips both
ROOT_CHECK_OWNER = "bat/_root.bat"
ROOT_CHECK_CALL = re.compile(r"_root\.bat", re.IGNORECASE)
REACHES_ROOT_CHECK = re.compile(r"_run\.bat|comfyui_bootstrap\.bat", re.IGNORECASE)


def _executed_lines(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not COMMENT_LINE.match(line))


def batch_runner_issues() -> list[str]:
    """A batch sets RUN_MODULE and calls the runner. It never repeats what the runner owns."""
    issues = []
    for path in tracked_files():
        if path.suffix != ".bat" or not path.is_relative_to(project_cfg.BAT_DIR):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        text = path.read_text(encoding="utf-8-sig")
        issues += _batch_runner_issue(relative, text)
        issues += _root_check_issue(relative, text)
        issues += _shell_mirror_issue(path, relative, text)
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
    """The shell mirror exists and names the same RUN_MODULE as its batch."""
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
    return [f"Batch neither calls _run.bat nor bat/_root.bat, so it never checks its root: {relative}"]


def placement_issues() -> list[str]:
    """Every tracked file directly inside a high-level folder, whatever its type."""

    issues: list[str] = []
    for entry in tracked_files():
        if entry.parent in PLACEMENT_NAMES or entry.parent in PLACEMENT_SUFFIXES:
            issues += _placement_issues(entry) or []
    return issues


def symlink_issues() -> list[str]:
    """No tracked path may be a symlink: a shortcut carries a machine path and a clone cannot follow it.

    Git stores a symlink as its target text, so a link to `C:/...` commits the path itself. The blob is
    small, which is why the large-file rule never sees it. A directory junction is worse: git records it
    as a plain folder and copies whatever it pointed at.
    """
    issues: list[str] = []
    for path in tracked_files():
        if path.is_symlink():
            target = path.readlink() if hasattr(path, "readlink") else ""
            issues.append(f"Tracked symlink: {folder_label(path)} points at {str(target)[:120]}")
    return issues


def large_file_issues(limit_mib: int | None = None) -> list[str]:
    """A tracked file past the host's per-file cap is refused at push, after the work is committed.

    The limit sits below that cap, so the file has room to become a release asset or go to trash instead of
    being discovered by a remote refusal.
    """
    limit = LARGE_FILE_MIB if limit_mib is None else limit_mib
    issues: list[str] = []
    for path in tracked_files():
        try:
            size_mib = path.stat().st_size / BYTES_PER_MIB
        except OSError:
            continue
        if size_mib > limit:
            issues.append(f"Tracked file over {limit} MiB: {folder_label(path)} at {size_mib:.1f} MiB")
    return issues


TRASH_OWNER = "scripts/config/trash.py"


def trash_path_issues() -> list[str]:
    """The trash folder's path is built in one place, so its retention rule has one owner too.

    A second module that joins a `trash` segment can delete or prune what the owner decides to keep. Both
    owners then need the same edit, and the one nobody remembers is the one that loses data.
    """
    issues: list[str] = []
    for path in maintained_files():
        if path.suffix != ".py":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        # a fixture builds its own `trash` folder inside a temporary root, which is not this workspace's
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


def write_target_issues() -> list[str]:
    """A write target is a `project_config` constant, never built from this file's own location.

    `Path(__file__).parent / "tests/notes/page.md"` is relative to the module, so the write lands in the
    module's own folder while the tracked copy is never updated. The write still succeeds, so no error
    follows. A page is the usual victim and any output shares the fault, so the rule reads write targets:
    `write_text`, `write_bytes`, `touch`, `open(..., "w")` and the `replace`/`rename` destination.
    """
    issues: list[str] = []
    for path in maintained_files():
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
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


def indexed_files(root: Path | None = None) -> frozenset[str]:
    """Every path the commit would carry, staged additions included."""
    directory = root or project_cfg.BASE_DIR
    result = subprocess.run(
        ["git", "-C", str(directory), "ls-files", "-z"], capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise RuntimeError(f"git could not list the index: {result.stderr.strip()[:200]}")
    return frozenset(item for item in result.stdout.split("\0") if item)


def imported_modules(tree: ast.AST) -> set[str]:
    """Absolute `scripts.*` modules this file names in an import statement."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names if alias.name.startswith("scripts"))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.startswith("scripts"):
            modules.add(node.module)
    return modules


def resolves_module(module: str, indexed: frozenset[str]) -> bool:
    """Whether the index carries this module as a file, a package, or a namespace package."""
    base = module.replace(".", "/")
    return (
        f"{base}.py" in indexed
        or f"{base}/__init__.py" in indexed
        or any(path.startswith(f"{base}/") for path in indexed)
    )


def ignored_indexed(root: Path | None = None) -> list[str]:
    """Indexed paths that also match an ignore rule: forced in, so a clone inherits generated state."""
    directory = root or project_cfg.BASE_DIR
    result = subprocess.run(
        ["git", "-C", str(directory), "ls-files", "-ci", "--exclude-standard", "-z"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"git could not list ignored index entries: {result.stderr.strip()[:200]}")
    return sorted(item for item in result.stdout.split("\0") if item)


def index_issues(root: Path | None = None, paths: list[str] | None = None) -> list[str]:
    """The index carries every `scripts.*` import it names, and no file an ignore rule covers.

    A file that exists here but not in the commit can satisfy an import while proving nothing about a
    clone. A file forced in under an ignored path is app-written state every later run has to fight.
    """
    directory = root or project_cfg.BASE_DIR
    indexed = indexed_files(directory)
    issues = [f"{path}: indexed but matches an ignore rule; never force it in" for path in ignored_indexed(directory)]
    for path in sorted(indexed):
        if paths is not None and path not in paths:
            continue
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse((directory / path).read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        issues.extend(
            f"{path}: imports {module}, which the index does not carry"
            for module in sorted(imported_modules(tree))
            if not resolves_module(module, indexed)
        )
    return issues


def scoped(paths: list[str]) -> int:
    """Commit-level layout: per-file checks for the change, full audit when structure moved.

    Folder caps, naming, and placement of unchanged files cannot newly fail from a content edit, so
    they wait for push. A config, root, added, or deleted path can move those invariants, so it
    takes the full audit here.
    """
    base = project_cfg.BASE_DIR
    structural = not paths or any(
        Path(path).parent == Path(".")
        or path.startswith("scripts/config/")
        or path in {"pyproject.toml", ".gitattributes", ".agents/FOLDERS.md"}
        or not (base / path).is_file()
        for path in paths
    )
    if structural:
        return main()
    files = [base / path for path in paths if (base / path).is_file()]
    issues: list[str] = []
    for path in files:
        issues += owner_issues(path)
        if path.suffix == ".bat":
            issues += batch_issues(path, path.read_text(encoding="utf-8-sig"))
    py_paths = [path.relative_to(base).as_posix() for path in files if path.suffix == ".py"]
    issues += index_issues(paths=py_paths)
    for issue in issues[:MAX_REPORTED]:
        print(f"[FAIL] {issue}")
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further issues; output bounded at {MAX_REPORTED}")
    print(f"[{'FAIL' if issues else 'OK'}] Layout: {len(files)} changed file(s), {len(issues)} issues")
    return int(bool(issues))


def main() -> int:
    files = maintained_files()
    issues = (
        configuration_issues()
        + native_mapping_issues()
        + naming_issues()
        + policy_limit_issues()
        + placement_issues()
        + batch_placement_issues()
        + batch_runner_issues()
        + large_file_issues()
        + trash_path_issues()
        + write_target_issues()
        + symlink_issues()
        + index_issues()
    )
    for path in files:
        issues += owner_issues(path)
        if path.suffix == ".bat":
            issues += batch_issues(path, path.read_text(encoding="utf-8-sig"))
    for issue in issues[:MAX_REPORTED]:
        print(f"[FAIL] {issue}")
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further issues; output bounded at {MAX_REPORTED}")
    print(f"[{'FAIL' if issues else 'OK'}] Layout: {len(files)} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
