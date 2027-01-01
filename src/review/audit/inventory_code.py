"""Review repository structure, source-file sizes and Python function complexity."""

import ast
import io
import json
import os
import re
import subprocess
import sys
import time
import tokenize
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from src.config import project_config as project_cfg
from src.download.frameworks import framework_catalog
from src.review.audit.local import workspace_totals as workspace_totals_module
from src.shared.file_sets import tracked_files
from src.shared.io.generated_page import metadata_lines
from src.shared.io.json_values import object_value
from src.shared.section_output import emit_capped
from src.shared.tables import render_table

MIN_FOLDER_ITEMS = 3
MAX_FOLDER_ITEMS = 20
SKILLS_PREFIX = project_cfg.repo_relative(project_cfg.AGENTS_SKILLS_DIR) + "/"
COMPONENT_CONFIG_DIRS = frozenset(
    project_cfg.repo_relative(component.config_dir) for component in project_cfg.COMPONENTS.values()
)
PLATFORM_LAYOUT_NAMES = frozenset({"windows", "linux"})
WARN_FILE_LINES = 600
MAX_FILE_LINES = 800
LARGEST_FUNCTIONS = 20
DEBT_DOC = project_cfg.GENERATED_COMPLEXITY_DEBT_PAGE
DEBT_PREAMBLE = (
    "# McCabe debt",
    "",
    *metadata_lines(
        "src.review.audit.inventory_code --complexity-debt",
        "List Python functions above the complexity gate and their C901 complexity debt.",
        "A ruff C90 scan of the tracked Python source with noqa annotations ignored.",
    ),
    "",
    "Functions above the gate of 10. Each carries `# noqa: C901`. Delete the annotation when the function is split.",
    "",
    "| Complexity | Function |",
    "| ---: | --- |",
)
EXCLUDED = {".git", "state", "__pycache__", ".pytest_cache", ".ruff_cache"}
SOURCE_SUFFIXES = frozenset({".py", ".md", ".js", ".cjs", ".mjs", ".ts", ".html", ".css"})


@cache
def _repeating_heavy_names() -> tuple[str, ...]:
    payload = object_value(
        json.loads(project_cfg.HEAVY_TREES_FILE.read_text(encoding="utf-8")), str(project_cfg.HEAVY_TREES_FILE)
    )
    repeating = payload.get("repeating")
    return tuple(str(name) for name in repeating) if isinstance(repeating, list) else ()


def _is_repeating_heavy(name: str) -> bool:
    return any(name == item or name.startswith(item + "-") for item in _repeating_heavy_names())


def _excluded(name: str) -> bool:
    """A cache, a generated tree or any virtual environment, including a renamed `.venv-old`."""
    return name in REVIEW_EXCLUDED or name.startswith(".venv")


REVIEW_EXCLUDED = EXCLUDED | {
    "graphify-out",
    "runs",
    "frameworks",
    "data",
    "trash",
    "output",
    "node_modules",
    "vendor",
    "dist",
    "build",
    ".mypy_cache",
    ".zed",
    ".commandcode",
    "old",
    "retired",
}
TREE_KINDS = {
    "frameworks": "installs",
    "data": "weights",
    ".venv": "environment",
    ".git": "git history",
    "trash": "trash",
    ".pytest_cache": "caches",
    ".zed": "editor state",
    "graphify-out": "caches",
}
EVIDENCE_TREES = project_cfg.EVIDENCE_TREES
GIB = 1024**3
GROUP_PROMPT = 5
SECTION_HEADER = re.compile(r"^# --- ", re.MULTILINE)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
INLINE_NOQA = re.compile(r"#\s*noqa\b", re.IGNORECASE)
BLOCKS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.TryStar, ast.Match)


@dataclass(frozen=True)
class FunctionSize:
    path: str
    name: str
    line: int
    code_lines: int
    depth: int


def _nesting(node: ast.AST, depth: int = 0) -> int:
    """An elif is an alternative at the same level, not a nested if."""
    if isinstance(node, (*FUNCTIONS, ast.ClassDef, ast.Lambda)):
        return depth
    current = depth + int(isinstance(node, BLOCKS))
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        current += len(node.generators)
    result = current
    for field, value in ast.iter_fields(node):
        children = value if isinstance(value, list) else [value]
        for child in children:
            if not isinstance(child, ast.AST):
                continue
            is_elif = (
                isinstance(node, ast.If)
                and field == "orelse"
                and isinstance(child, ast.If)
                and child.col_offset == node.col_offset
            )
            base = depth if is_elif else current
            result = max(result, _nesting(child, base))
    return result


def _code_line_numbers(source: str, tree: ast.Module) -> set[int]:
    ignored = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, *FUNCTIONS, ast.ClassDef)):
            continue
        body = getattr(node, "body", None)
        first = body[0] if isinstance(body, list) and body else None
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            ignored.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    lines = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type in (
            tokenize.COMMENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.ENDMARKER,
            tokenize.ENCODING,
        ):
            continue
        lines.update(range(token.start[0], token.end[0] + 1))
    return lines - ignored


def _inspect_source(source: str, path: str) -> list[FunctionSize]:
    tree = ast.parse(source, filename=path)
    code_lines = _code_line_numbers(source, tree)
    results = []
    for node in ast.walk(tree):
        if not isinstance(node, FUNCTIONS):
            continue
        own_lines = {line for line in code_lines if node.lineno <= line <= (node.end_lineno or node.lineno)}
        for child in ast.walk(node):
            if child is node or not isinstance(child, (*FUNCTIONS, ast.ClassDef)):
                continue
            for statement in child.body:
                own_lines.difference_update(range(statement.lineno, (statement.end_lineno or statement.lineno) + 1))
        count = len(own_lines)
        depth = max((_nesting(child) for child in node.body), default=0)
        results.append(FunctionSize(path, node.name, node.lineno, count, depth))
    return results


def maintained_python(root: Path):
    for directory, folders, files in os.walk(root):
        parent = Path(directory)
        folders[:] = [name for name in folders if not _excluded(name) and not (parent == root and name == "tests")]
        for name in sorted(files):
            if name.endswith(".py"):
                yield parent / name


FolderRecord = dict[str, int | str]
SourceFileRecord = dict[str, int | str]


class FolderInventory(NamedTuple):
    """The folder rows and the source-file rows, which the report and the checks both read."""

    folders: list[FolderRecord]
    source_files: list[SourceFileRecord]


class FolderEnds(NamedTuple):
    """Both ends of the folder rule, from one pass over the same rows."""

    single: list[FolderRecord]
    small: list[FolderRecord]
    crowded: list[FolderRecord]
    chained: list[FolderRecord]


def repository_inventory(root: Path) -> FolderInventory:
    """a shell mirror beside its batch is the same entry point in another shell, not a second one."""
    folders: list[FolderRecord] = []
    source_files: list[SourceFileRecord] = []
    for directory, children, names in os.walk(root):
        parent = Path(directory)
        children[:] = sorted(name for name in children if not _excluded(name))
        visible_names = [name for name in names if name not in {"Thumbs.db", ".DS_Store"}]
        markdown_files = sum(Path(name).suffix.lower() == ".md" for name in visible_names)
        python_modules = sum(
            Path(name).suffix.lower() == ".py" and name.lower() != "__init__.py" for name in visible_names
        )
        batch_stems = {Path(name).stem for name in visible_names if Path(name).suffix.lower() == ".bat"}
        mirrors = sum(
            1 for name in visible_names if Path(name).suffix.lower() == ".sh" and Path(name).stem in batch_stems
        )
        rule_files = len(visible_names) - sum(name == "__init__.py" for name in visible_names) - mirrors
        folders.append(
            {
                "directory": "." if parent == root else parent.relative_to(root).as_posix(),
                "files": len(visible_names),
                "rule_files": rule_files,
                "subdirectories": len(children),
                "items": rule_files + len(children),
                "markdown_files": markdown_files,
                "python_modules": python_modules,
            }
        )
        for name in visible_names:
            path = parent / name
            if path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            try:
                line_count = len(path.read_text(encoding="utf-8-sig", errors="replace").splitlines())
            except OSError:
                continue
            source_files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "type": path.suffix.lower().lstrip("."),
                    "lines": line_count,
                }
            )
    folders.extend(_framework_layout_rows(root))
    folders.sort(key=lambda item: str(item["directory"]).casefold())
    source_files.sort(key=lambda item: (-int(item["lines"]), str(item["path"]).casefold()))
    return FolderInventory(folders, source_files)


def _configured_framework_paths() -> list[str]:
    """Configured component and tool install paths, relative to `frameworks/`."""
    paths: set[str] = set()
    for component in project_cfg.COMPONENTS.values():
        paths.add(component.framework_dir.relative_to(project_cfg.FRAMEWORKS_DIR).as_posix())
    for tool in framework_catalog.TOOLS:
        for name in (tool.name, tool.source_checkout):
            if name:
                paths.add(project_cfg.framework_install_dir(name).relative_to(project_cfg.FRAMEWORKS_DIR).as_posix())
    return sorted(path for path in paths if path not in {"", "."})


def _framework_layout_rows(root: Path, layout_paths: Iterable[str] | None = None) -> list[FolderRecord]:
    """Folder rows for framework containers down to configured install roots, never their content."""
    frameworks = root / "frameworks"
    if not frameworks.is_dir():
        return []
    configured = {Path(path).as_posix().strip("/") for path in (layout_paths or _configured_framework_paths())}
    layout: set[str] = set()
    for path in configured:
        parts = Path(path).parts
        layout.update("/".join(parts[:index]) for index in range(1, len(parts) + 1))
    containers = ["", *sorted(c for c in layout if any(p.startswith(c + "/") for p in configured))]
    rows: list[FolderRecord] = []
    for container in containers:
        folder = frameworks if not container else frameworks / container
        if not folder.is_dir():
            continue
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        files = [
            entry
            for entry in entries
            if entry.is_file(follow_symlinks=False) and entry.name not in {"Thumbs.db", ".DS_Store"}
        ]
        subdirectories = sum(
            1
            for entry in entries
            if entry.is_dir(follow_symlinks=False) and not _excluded(entry.name) and not _is_repeating_heavy(entry.name)
        )
        rule_files = sum(entry.name != "__init__.py" for entry in files)
        rows.append(
            {
                "directory": f"frameworks/{container}" if container else "frameworks",
                "files": len(files),
                "rule_files": rule_files,
                "subdirectories": subdirectories,
                "items": rule_files + subdirectories,
                "markdown_files": sum(Path(entry.name).suffix.lower() == ".md" for entry in files),
                "python_modules": sum(
                    Path(entry.name).suffix.lower() == ".py" and entry.name.lower() != "__init__.py" for entry in files
                ),
            }
        )
    return rows


TreeTotal = workspace_totals_module.TreeTotal
tree_totals_classified = workspace_totals_module.tree_totals_classified


def _workspace_totals(root: Path, *, owned: set[Path] | None = None) -> list[TreeTotal]:
    """Delegate to the workspace totals owner."""
    return workspace_totals_module.workspace_totals(root, owned=owned)


def _workspace_report(totals: list[TreeTotal], tracked: int) -> list[str]:
    """Delegate to the workspace totals owner."""
    return workspace_totals_module.workspace_report(totals, tracked)


def _section_group_prompts(root: Path) -> list[tuple[str, int]]:
    """Files whose section headers pass the prompt, which asks for a split when the file is next touched."""
    prompts: list[tuple[str, int]] = []
    for path in maintained_python(root):
        try:
            count = len(SECTION_HEADER.findall(path.read_text(encoding="utf-8-sig", errors="replace")))
        except OSError:
            continue
        if count > GROUP_PROMPT:
            prompts.append((path.relative_to(root).as_posix(), count))
    return sorted(prompts, key=lambda item: (-item[1], item[0]))


def _group_prompt_report(prompts: list[tuple[str, int]]) -> list[str]:
    """Name the files over the prompt, with the reading that a group is a stage rather than a fault."""
    lines = [
        "",
        f"## Section groups (prompt at more than {GROUP_PROMPT})",
        "",
        f"{len(prompts)} file(s) pass the prompt. Split these when next touched; this is not a failure.",
        "",
        "| File | Sections |",
        "| --- | ---: |",
    ]
    lines.extend(f"| {path} | {count} |" for path, count in prompts)
    return lines


def _folder_inventory_report(
    folders: list[FolderRecord],
    single_folders: list[FolderRecord],
    small_folders: list[FolderRecord],
    crowded_folders: list[FolderRecord],
    chained_folders: list[FolderRecord] | None = None,
) -> list[str]:
    lines = [
        "",
        "## Folder contents",
        "",
        "| Folder | Files | Subdirectories | Total items | .md files | Python modules* |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines.extend(
        f"| {item['directory']} | {item['files']} | {item['subdirectories']} | {item['items']} | "
        f"{item['markdown_files']} | {item['python_modules']} |"
        for item in folders
    )
    lines.extend(
        (
            "",
            "*Python modules exclude `__init__.py`.*",
            "",
            f"## Folder rule: at most {MAX_FOLDER_ITEMS} direct files, fewer than {MIN_FOLDER_ITEMS + 1} is a "
            f"candidate",
            "",
            "Counts exclude `__init__.py`, and a `.sh` mirror beside its `.bat` counts as one entry point.",
            "Small folders are prompts; crowded and one-file folders fail. Folder rules: `.agents/rules/FOLDERS.md`.",
            "",
            "### Single-file folders (fails the gate)",
            "",
        )
    )
    lines.extend(f"- {item['directory']} ({item['items']} item(s))" for item in single_folders)
    if not single_folders:
        lines.append("None.")
    lines.extend(("", "### Over the cap (fails the gate)", ""))
    lines.extend(f"- {item['directory']} ({item['items']} item(s))" for item in crowded_folders)
    if not crowded_folders:
        lines.append("None.")
    lines.extend(
        (
            "",
            f"### Merge candidates (2 to {MIN_FOLDER_ITEMS} direct files)",
            "",
            "Review whether these groups have a distinct owner before merging; low counts alone are not a violation.",
            "",
            "| Folder | Items | .md files | Python modules* |",
            "| --- | ---: | ---: | ---: |",
        )
    )
    lines.extend(
        f"| {item['directory']} | {item['items']} | {item['markdown_files']} | {item['python_modules']} |"
        for item in small_folders
    )
    if not small_folders:
        lines.append("| None | - | - | - |")
    lines.extend(("", "### Single-child chains (collapse into the child)", ""))
    lines.extend(f"- {item['directory']}" for item in chained_folders or [])
    if not chained_folders:
        lines.append("None.")
    return lines


def _suppression_section(suppressions: list[str]) -> list[str]:
    lines = [
        "",
        "## Inline suppressions",
        "",
        "Every suppression belongs in `pyproject.toml`; an inline annotation fails the gate.",
        "",
    ]
    return [*lines, *(f"- {item}" for item in suppressions)] if suppressions else [*lines, "None."]


def _dependency_section(counts: dict[str, int]) -> list[str]:
    if not counts:
        return []
    return [
        "",
        "## Dependencies",
        "",
        f"{counts['locked']} locked; {counts['installed']} installed; "
        f"{counts['leftovers']} leftovers; {counts['drift']} lock issues.",
    ]


def empty_folders(roots: Iterable[Path]) -> list[Path]:
    """Folders under `roots` holding no files at all, in path order.

    Git never tracks an empty folder, so one in a source tree is a leftover a move or cleanup
    forgot. Runtime-created trees are the caller's to scope out.
    """
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for folder in sorted(root.rglob("*")):
            if not folder.is_dir() or "__pycache__" in folder.parts:
                continue
            if not any(item.is_file() for item in folder.rglob("*")):
                found.append(folder)
    return found


def _single_file_layout(directory: str) -> bool:
    """Whether a one-file folder is required: a skill package, harness locale, component, tool config or OS area."""
    parts = Path(directory).parts
    if len(parts) == 3 and parts[0] == "harness" and parts[2] == "locale":
        return True
    if directory == ".qmd":
        return True
    if directory.startswith(SKILLS_PREFIX) or directory in COMPONENT_CONFIG_DIRS:
        return True
    return bool(PLATFORM_LAYOUT_NAMES & set(parts))


def folder_validation(folders: list[FolderRecord]) -> FolderEnds:
    """Both ends of the folder rule: a one-file folder fails, a sparse one is a candidate, a full one fails.

    `__init__` does not count: a package holding one module is that module with a wrapper around it.

    a folder with no direct files and exactly one subfolder is a wrapper around its child:
      collapsing it changes nothing but the path, so it is always a merge candidate
    """
    single = [
        item
        for item in folders
        if int(item["rule_files"]) == 1
        and int(item["subdirectories"]) == 0
        and not _single_file_layout(str(item["directory"]))
    ]
    small = [item for item in folders if 1 < int(item["rule_files"]) <= MIN_FOLDER_ITEMS]
    crowded = [item for item in folders if int(item["rule_files"]) > MAX_FOLDER_ITEMS]
    chained = [item for item in folders if int(item["rule_files"]) == 0 and int(item["subdirectories"]) == 1]
    return FolderEnds(single, small, crowded, chained)


class FileLengths(NamedTuple):
    """The file rule from one pass: over the cap and under watch."""

    over: list[SourceFileRecord]
    long: list[SourceFileRecord]


def file_lengths(source_files: list[SourceFileRecord]) -> FileLengths:
    """Every file over the cap fails, and every file over the warning is listed for a split."""
    over = [item for item in source_files if int(item["lines"]) > MAX_FILE_LINES]
    long = [item for item in source_files if WARN_FILE_LINES < int(item["lines"]) <= MAX_FILE_LINES]
    return FileLengths(over, long)


def _file_length_report(lengths: FileLengths) -> list[str]:
    """The file rule's section: what fails and what is approaching the cap."""
    lines = [
        "",
        f"## File rule: at most {MAX_FILE_LINES} lines, above {WARN_FILE_LINES} wants splitting",
        "",
        "### Over the cap (fails the gate)",
        "",
    ]
    lines.extend(f"- {item['path']} ({item['lines']} lines)" for item in lengths.over)
    if not lengths.over:
        lines.append("None.")
    lines.extend(("", f"### Over {WARN_FILE_LINES} lines (split when next touched)", ""))
    lines.extend(f"- {item['path']} ({item['lines']} lines)" for item in lengths.long)
    if not lengths.long:
        lines.append("None.")
    return lines


def _print_file_lengths(lengths: FileLengths) -> None:
    """The gate's lines for the file rule."""
    if lengths.over:
        print(f"[FAIL] {len(lengths.over)} file(s) over {MAX_FILE_LINES} lines; split them by purpose")
        print(render_table([[item["path"], str(item["lines"])] for item in lengths.over], ("file", "lines")))
    if lengths.long:
        print(f"[INFO] {len(lengths.long)} file(s) over {WARN_FILE_LINES} lines; split when next touched")


def _print_folder_candidates(small_folders: list[FolderRecord], chained_folders: list[FolderRecord]) -> None:
    """The advisory folder lines: sparse folders and single-child chains are prompts, not failures."""
    for count, message in (
        (len(small_folders), f"merge candidate(s) at 2 to {MIN_FOLDER_ITEMS} direct files; see report."),
        (len(chained_folders), "single-child chain(s); collapse into the child, see report."),
    ):
        if count:
            print(f"[INFO] {count} {message}")


def _report(
    results: list[FunctionSize],
    files: int,
    folders: list[FolderRecord],
    source_files: list[SourceFileRecord],
    artifacts: Path,
    suppressions: list[str],
    dependencies: dict[str, int] | None = None,
    totals: list[TreeTotal] | None = None,
) -> int:
    single_folders, small_folders, crowded_folders, chained_folders = folder_validation(folders)
    lengths = file_lengths(source_files)
    groups = _section_group_prompts(project_cfg.SRC_DIR)
    largest = sorted(results, key=lambda item: (-item.code_lines, -item.depth, item.path, item.line))[
        :LARGEST_FUNCTIONS
    ]
    payload = {
        "files": files,
        "functions": len(results),
        "largest_functions": [asdict(item) for item in largest],
        "folders": folders,
        "sparse_folders": single_folders,
        "small_folder_candidates": small_folders,
        "crowded_folders": crowded_folders,
        "chained_folders": chained_folders,
        "files_over_cap": lengths.over,
        "long_files": lengths.long,
        "source_file_lines": source_files,
        "section_group_prompts": [{"path": path, "sections": count} for path, count in groups],
        "inline_suppressions": suppressions,
        "dependencies": dependencies or {},
        "workspace_totals": [item._asdict() for item in totals] if totals else [],
    }
    lines = [
        "# Repository code review",
        "",
        f"{len(folders)} folders; {len(source_files)} source files; {files} maintained Python files audited; "
        f"{len(results)} functions.",
        "",
        "Function size is context, not a gate. Rules: `.agents/rules/CODE.md` and `.agents/rules/FOLDERS.md`.",
        "`--measure` adds the whole-workspace pass. JavaScript/TypeScript line counts are excluded.",
        "",
        "## Largest Python and Markdown files",
        "",
        "| File | Type | Lines |",
        "| --- | --- | ---: |",
    ]
    if totals is not None:
        report_lines = _workspace_report(totals, len(tracked_files()))
        lines.extend(report_lines)
    lines.extend(f"| {item['path']} | {item['type']} | {item['lines']} |" for item in source_files[:100])
    lines.extend(_folder_inventory_report(folders, single_folders, small_folders, crowded_folders, chained_folders))
    lines.extend(_group_prompt_report(groups))
    lines.extend(_file_length_report(lengths))
    lines.extend(
        (
            "",
            f"## Largest functions (top {LARGEST_FUNCTIONS})",
            "",
            "| File:line | Function | Code lines | Depth |",
            "| --- | --- | ---: | ---: |",
        )
    )
    lines.extend(f"| {item.path}:{item.line} | {item.name} | {item.code_lines} | {item.depth} |" for item in largest)
    lines.extend(_suppression_section(suppressions))
    lines.extend(_dependency_section(dependencies or {}))
    (artifacts / "review.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    (artifacts / "review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[INFO] {len(folders)} folders, {len(source_files)} source files; {len(results)} functions")
    if suppressions:
        print(f"[FAIL] {len(suppressions)} inline suppression(s); move them into pyproject.toml")
        emit_capped(suppressions, 10)
    if crowded_folders:
        print(f"[FAIL] {len(crowded_folders)} folder(s) over {MAX_FOLDER_ITEMS} direct files; split them by purpose")
        print(render_table([[item["directory"], str(item["items"])] for item in crowded_folders], ("folder", "items")))
    if single_folders:
        print(f"[FAIL] {len(single_folders)} folder(s) holding one file and nothing else; move it to the parent")
        print(render_table([[item["directory"], "1"] for item in single_folders], ("folder", "files")))
    _print_file_lengths(lengths)
    if groups:
        print(f"[INFO] {len(groups)} file(s) over {GROUP_PROMPT} section groups; split when next touched")
    _print_folder_candidates(small_folders, chained_folders)
    print(f"[INFO] Review report: {artifacts / 'review.md'}")
    return bool(suppressions or crowded_folders or single_folders or lengths.over)


def _debt_row(item: dict[str, Any], root: Path) -> tuple[int, str, str]:
    match = re.search(r"`(.+)` is too complex \((\d+) >", str(item.get("message", "")))
    location = item.get("location") or {}
    path = Path(str(item.get("filename", ""))).relative_to(root).as_posix()
    if not match:
        return 0, f"{path}:{location.get('row', 0)}", "?"
    return int(match.group(2)), f"{path}:{location.get('row', 0)}", f"`{match.group(1)}`"


def _complexity_debt(root: Path) -> int:
    """Rewrite the debt table from ruff's McCabe count with the grandfathering noqa ignored."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--config",
            "pyproject.toml",
            "--select",
            "C90",
            "--ignore-noqa",
            "--output-format",
            "json",
            ".",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    rows = sorted(
        (_debt_row(item, root) for item in json.loads(result.stdout or "[]") if item.get("code") == "C901"),
        key=lambda row: (-row[0], row[1]),
    )
    lines = [*DEBT_PREAMBLE, *(f"| {score} | `{path}` {name} |" for score, path, name in rows)]
    if not rows:
        lines.append("| None | - |")
    lines.extend(("", f"Remaining: {len(rows)}."))
    DEBT_DOC.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(rows)


def _python_sources(root: Path):
    """Every maintained Python file, tests included. Generated evidence and vendors excluded."""
    for directory, folders, names in os.walk(root):
        parent = Path(directory)
        folders[:] = sorted(name for name in folders if not _excluded(name))
        for name in sorted(names):
            if name.endswith(".py"):
                yield parent / name


def _comment_lines(source: str):
    """(line number, comment text) for real comments. Docstrings and string literals are prose, not suppressions."""
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                yield token.start[0], token.string
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return


def _suppression_issues(root: Path) -> list[str]:
    """Inline `# noqa` is banned: every suppression belongs in pyproject's per-file ignores."""
    issues = []
    for path in _python_sources(root):
        try:
            source = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for number, comment in _comment_lines(source):
            if INLINE_NOQA.search(comment):
                issues.append(f"Inline suppression: {path.relative_to(project_cfg.BASE_DIR).as_posix()}:{number}")
    return issues


def line_limit_issues(paths: list[Path]) -> list[str]:
    """Changed source files over the 800-line cap, before the slower gate runs."""
    issues: list[str] = []
    for path in paths:
        if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        try:
            lines = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            continue
        if lines > MAX_FILE_LINES:
            try:
                name = path.relative_to(project_cfg.BASE_DIR).as_posix()
            except ValueError:
                name = path.as_posix()
            issues.append(f"{name}: {lines} lines exceeds {MAX_FILE_LINES}; split it by purpose")
    return issues


def main(dependencies: dict[str, int] | None = None, paths: list[Path] | None = None) -> int:
    """the folder rows and the length rules need the tree. A scoped run reads only the change's files."""
    if "--complexity-debt" in sys.argv[1:]:
        print(f"[INFO] Complexity debt rows: {_complexity_debt(project_cfg.BASE_DIR)} -> {DEBT_DOC.name}")
        return 0
    root = project_cfg.SRC_DIR
    files = list(maintained_python(root)) if paths is None else [path for path in paths if path.is_file()]
    results = [
        result
        for path in files
        for result in _inspect_source(path.read_text(encoding="utf-8-sig"), path.relative_to(root).as_posix())
    ]
    folders, source_files = repository_inventory(project_cfg.BASE_DIR)
    suppressions = _suppression_issues(root)
    totals = _workspace_totals(project_cfg.BASE_DIR) if "--measure" in sys.argv[1:] else None
    artifacts = project_cfg.component("shared").generated_dir / "code_review" / str(time.time_ns())
    artifacts.mkdir(parents=True, exist_ok=False)
    status = _report(results, len(files), folders, source_files, artifacts, suppressions, dependencies, totals)
    return int(bool(suppressions) or status)


if __name__ == "__main__":
    raise SystemExit(main())
