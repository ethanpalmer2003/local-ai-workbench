"""Inspect, retire or remove a framework component across config, updater, models and installs.

A dry run is the default. `retire --apply` adds the component's active catalog rows to the central
deactivated registry and archives installed paths while keeping the reinstall recipe. `remove --apply`
strips component and updater config, removes source and install paths, and retires catalog models.
Both regenerate generated pages and print remaining tracked references for cleanup.
"""

import argparse
import ast
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from src.config import project_config as project_cfg
from src.config.models import catalog
from src.config.shared import deactivated
from src.config.trash import archive_path
from src.download.frameworks import framework_catalog
from src.shared import file_sets
from src.shared.io import atomic
from src.shared.io.paths import display_path
from src.shared.section_output import save_findings
from src.shared.tables import render_table
from src.tools.maintenance import model_admin

MAX_REPORTED = 80
GENERATED = (
    ("src.tools.reporting.asr_engines", ()),
    ("src.tools.reporting.language_matrix", ()),
    ("src.tools.reporting.capability_matrix", ()),
    ("src.tools.reporting.engine_roster", ()),
    ("src.review.registries.navigation", ("--write",)),
)


@dataclass(frozen=True)
class _Framework:
    key: str
    component: project_cfg.ComponentPaths
    tools: tuple[str, ...]
    models: tuple[str, ...]


def _belongs(value: str, key: str) -> bool:
    return value == key or value.startswith(key + "/")


def _resolve(key: str) -> _Framework:
    if key not in project_cfg.COMPONENTS:
        known = ", ".join(sorted(project_cfg.COMPONENTS))
        raise SystemExit(f"[FAIL] Unknown component: {key}. Known components: {known}")
    component = project_cfg.component(key)
    tools = tuple(tool.name for tool in framework_catalog.TOOLS if _belongs(tool.name, key))
    models = tuple(model.label for model in catalog.load_catalog(overlay=False) if _belongs(model.group, key))
    return _Framework(key, component, tools, models)


def _shared_components(framework: _Framework) -> tuple[str, ...]:
    target = framework.component.framework_dir
    return tuple(
        sorted(
            key
            for key in project_cfg.COMPONENTS
            if key != framework.key
            and not _belongs(key, framework.key)
            and project_cfg.component(key).framework_dir == target
        )
    )


def _source_paths(framework: _Framework) -> tuple[Path, ...]:
    relative = Path(framework.key)
    roots = (project_cfg.CONFIG_DIR, project_cfg.SRC_DIR / "launchers", project_cfg.SRC_DIR / "download/frameworks")
    found: list[Path] = []
    for root in roots:
        for candidate in (root / relative, root / relative.with_suffix(".py")):
            if candidate.exists() and candidate not in found:
                found.append(candidate)
    return tuple(sorted(found))


def _state_paths(framework: _Framework) -> tuple[Path, ...]:
    component = framework.component
    paths = (component.state_dir, component.logs_dir, component.cache_dir, component.generated_dir)
    return tuple(sorted(path for path in paths if path.exists()))


def _drop_lines(lines: list[str], drop: set[int]) -> str:
    return "".join(line for index, line in enumerate(lines) if index + 1 not in drop)


def _node_lines(node: ast.stmt | ast.expr) -> set[int]:
    end = node.end_lineno or node.lineno
    return set(range(node.lineno, end + 1))


def _references_component(node: ast.AST, key: str) -> bool:
    for child in ast.walk(node):
        if (
            isinstance(child, ast.Call)
            and isinstance(child.func, ast.Name)
            and child.func.id == "component"
            and child.args
            and isinstance(child.args[0], ast.Constant)
            and isinstance(child.args[0].value, str)
            and _belongs(child.args[0].value, key)
        ):
            return True
    return False


def _references_names(node: ast.AST, names: set[str]) -> bool:
    return any(isinstance(child, ast.Name) and child.id in names for child in ast.walk(node))


def _strip_component_tuple(value: ast.DictComp, key: str, drop: set[int]) -> None:
    for generator in value.generators:
        if not isinstance(generator.iter, (ast.Tuple, ast.List)):
            continue
        for element in generator.iter.elts:
            if isinstance(element, ast.Constant) and isinstance(element.value, str) and _belongs(element.value, key):
                drop.add(element.lineno)


def _strip_model_discovery(
    statement: ast.Assign | ast.AnnAssign, value: ast.Dict, key: str, drop: set[int]
) -> str | None:
    kept = {}
    changed = False
    for k_node, v_node in zip(value.keys, value.values, strict=True):
        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str) and _belongs(k_node.value, key):
            changed = True
            continue
        if isinstance(k_node, ast.Constant) and isinstance(v_node, ast.Constant):
            kept[k_node.value] = v_node.value
    if not changed:
        return None
    drop.update(_node_lines(statement))
    return f"MODEL_DISCOVERY_SUBDIRS = {json.dumps(kept)}\n"


def _strip_component_overrides(call: ast.Call, key: str, drop: set[int]) -> None:
    if not (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "update"
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "COMPONENTS"
        and call.args
        and isinstance(call.args[0], ast.Dict)
    ):
        return
    for k_node, v_node in zip(call.args[0].keys, call.args[0].values, strict=True):
        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str) and _belongs(k_node.value, key):
            drop.update(range(k_node.lineno, (v_node.end_lineno or v_node.lineno) + 1))


def _assigned_names(statement: ast.Assign | ast.AnnAssign) -> set[str]:
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    return {target.id for target in targets if isinstance(target, ast.Name)}


def _strip_derived_constant(statement: ast.Assign | ast.AnnAssign, key: str, drop: set[int]) -> set[str]:
    names = _assigned_names(statement)
    if not names or statement.value is None or not _references_component(statement.value, key):
        return set()
    drop.update(_node_lines(statement))
    return names


def _strip_dependent_constants(tree: ast.Module, removed_names: set[str], drop: set[int]) -> None:
    changed = True
    while changed:
        changed = False
        for statement in tree.body:
            if not isinstance(statement, (ast.Assign, ast.AnnAssign)) or statement.value is None:
                continue
            names = _assigned_names(statement)
            if names and not (names & removed_names) and _references_names(statement.value, removed_names):
                drop.update(_node_lines(statement))
                removed_names.update(names)
                changed = True


def _strip_assignment(
    statement: ast.Assign | ast.AnnAssign, key: str, drop: set[int]
) -> tuple[dict[int, str], set[str]]:
    replacements: dict[int, str] = {}
    names = _assigned_names(statement)
    value = statement.value
    if "COMPONENTS" in names and isinstance(value, ast.DictComp):
        _strip_component_tuple(value, key, drop)
    if "MODEL_DISCOVERY_SUBDIRS" in names and isinstance(value, ast.Dict):
        line = _strip_model_discovery(statement, value, key, drop)
        if line is not None:
            replacements[statement.lineno] = line
    removed = _strip_derived_constant(statement, key, drop) if value is not None else set()
    return replacements, removed


def _strip_project_config(text: str, key: str) -> str:
    tree = ast.parse(text)
    drop: set[int] = set()
    replacements: dict[int, str] = {}
    removed_names: set[str] = set()
    for statement in tree.body:
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            _strip_component_overrides(statement.value, key, drop)
        elif isinstance(statement, (ast.Assign, ast.AnnAssign)):
            changed, removed = _strip_assignment(statement, key, drop)
            replacements.update(changed)
            removed_names.update(removed)
    _strip_dependent_constants(tree, removed_names, drop)
    kept = []
    for index, line in enumerate(text.splitlines(keepends=True), start=1):
        if index in replacements:
            kept.append(replacements[index])
        elif index not in drop:
            kept.append(line)
    return "".join(kept)


def _tool_call_name(node: ast.AST) -> str | None:
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "ToolSpec"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return None
    return node.args[0].value


def _strip_updater_tools(text: str, key: str, tools: set[str]) -> tuple[str, list[str]]:
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    drop: set[int] = set()
    leftovers: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _tool_call_name(node)
        if name is None:
            continue
        if name not in tools and not _belongs(name, key):
            continue
        first = lines[node.lineno - 1].lstrip()
        tail = lines[(node.end_lineno or node.lineno) - 1].rstrip()
        if first.startswith("ToolSpec(") and (tail.endswith("),") or tail.endswith(")")):
            drop.update(_node_lines(node))
        else:
            leftovers.append(f"{node.lineno}: {name}")
    return _drop_lines(lines, drop), leftovers


def _strip_catalog_hooks(text: str, key: str, tools: set[str]) -> str:
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    drop: set[int] = set()
    for statement in tree.body:
        if not isinstance(statement, ast.Assign) or not isinstance(statement.targets[0], ast.Subscript):
            continue
        slice_node = statement.targets[0].slice
        if not isinstance(slice_node, ast.Constant) or not isinstance(slice_node.value, str):
            continue
        value = slice_node.value
        if value in tools or _belongs(value, key):
            drop.update(_node_lines(statement))
    return _drop_lines(lines, drop)


def _text_edits(framework: _Framework) -> dict[Path, str]:
    edits: dict[Path, str] = {}
    project_path = project_cfg.CONFIG_DIR / "project_config.py"
    text = project_path.read_text(encoding="utf-8")
    updated = _strip_project_config(text, framework.key)
    if updated != text:
        edits[project_path] = updated
    tool_set = set(framework.tools)
    for path in sorted((project_cfg.SRC_DIR / "download/frameworks").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        updated, _leftovers = _strip_updater_tools(text, framework.key, tool_set)
        if updated != text:
            edits[path] = updated
    catalog_path = project_cfg.SRC_DIR / "download/frameworks/framework_catalog.py"
    text = catalog_path.read_text(encoding="utf-8")
    updated = _strip_catalog_hooks(text, framework.key, tool_set)
    if updated != text:
        edits[catalog_path] = updated
    return edits


def _mention_needles(framework: _Framework) -> set[str]:
    needles = {framework.key, framework.key.replace("/", "."), *framework.tools}
    return {needle for needle in needles if needle}


def _mentions(framework: _Framework, files: list[Path] | None = None) -> list[tuple[str, int, str]]:
    needles = _mention_needles(framework)
    found: list[tuple[str, int, str]] = []
    for path in file_sets.tracked_files() if files is None else files:
        if path.suffix.lower() not in file_sets.TEXT_SUFFIXES:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        relative = display_path(path)
        for number, line in enumerate(lines, start=1):
            if any(needle in line for needle in needles):
                found.append((relative, number, line.strip()[:160]))
    return found


def _archive_list(framework: _Framework, include_source: bool, include_installed: bool) -> list[tuple[Path, Path]]:
    pairs: list[tuple[Path, Path]] = []
    shared = _shared_components(framework)
    if include_installed and not shared and framework.component.framework_dir.exists():
        pairs.append((framework.component.framework_dir, project_cfg.FRAMEWORKS_DIR))
    if include_installed:
        for path in _state_paths(framework):
            pairs.append((path, project_cfg.RUNS_DIR))
    if include_source:
        for path in _source_paths(framework):
            pairs.append((path, project_cfg.SRC_DIR))
    kept = []
    for path, root in pairs:
        if any(path != other and path.is_relative_to(other) for other, _ in pairs):
            continue
        kept.append((path, root))
    return kept


def _print_plan(framework: _Framework, edits: dict[Path, str]) -> None:
    tools = [[name] for name in framework.tools] or [["none"]]
    models = [[name] for name in framework.models] or [["none"]]
    print(f"[INFO] Component: {framework.key}")
    print(render_table(tools, ("updater tool",)))
    print(render_table(models, ("model",)))
    print(render_table([[display_path(path)] for path in edits] or [["none"]], ("edit",)))
    shared = _shared_components(framework)
    if shared:
        print(render_table([[name] for name in shared], ("shared component",)))
    installed = framework.component.framework_dir
    print(f"[INFO] Framework dir: {display_path(installed)} ({'present' if installed.exists() else 'absent'})")
    sources = _source_paths(framework)
    if sources:
        print(render_table([[display_path(path)] for path in sources], ("source path",)))


def _print_mentions(rows: list[tuple[str, int, str]]) -> None:
    if not rows:
        print("[OK] No tracked source mentions remain")
        return
    print(render_table([[path, str(line), text] for path, line, text in rows[:MAX_REPORTED]], ("file", "line", "text")))
    if len(rows) > MAX_REPORTED:
        saved = save_findings([f"{path}:{line}: {text}" for path, line, text in rows])
        print(
            f"[WARN] {len(rows) - MAX_REPORTED} further tracked mention(s) not shown; "
            f"full list of {len(rows)}: {display_path(saved)}"
        )


def _regenerate() -> int:
    status = 0
    for module, arguments in GENERATED:
        result = subprocess.run([sys.executable, "-m", module, *arguments], cwd=project_cfg.BASE_DIR, check=False)
        status = max(status, result.returncode)
    return status


def _apply(framework: _Framework, edits: dict[Path, str], archives: list[tuple[Path, Path]], keep_models: bool) -> int:
    for path, updated in edits.items():
        atomic.write_text(path, updated)
        print(f"[OK] edited {display_path(path)}")
    for path, root in archives:
        destination = archive_path(path, root, f"removed framework component: {framework.key}")
        if destination is not None:
            print(f"[OK] archived {display_path(path)} -> {display_path(destination)}")
    status = 0
    if not keep_models:
        for label in framework.models:
            code = model_admin.main(
                ["remove", label, "--delete-only", "--strip-references", "--include-docs", "--include-tests", "--apply"]
            )
            status = max(status, code)
    if status == 0:
        status = _regenerate()
    return status


def _deactivation_append(text: str, entries: dict[str, str]) -> str:
    """Append one YAML record per tool, keeping the registry's comment header and existing rows."""
    content = text.rstrip("\n") + "\n"
    for tool, reason in entries.items():
        if f"- tool: {tool}\n" in content:
            raise ValueError(f"Tool is already deactivated: {tool}")
        lines = reason.strip().splitlines() or [""]
        content += f"- tool: {tool}\n  reason: >-\n"
        content += "".join(f"    {line}\n" for line in lines)
    return content


def _active_tools(framework: _Framework) -> list[str]:
    by_name = {tool.name: tool for tool in framework_catalog.TOOLS}
    return [name for name in framework.tools if name in by_name and by_name[name].in_use]


def _retire_archives(framework: _Framework, other_roots: list[str], keep_installed: bool) -> list[tuple[Path, Path]]:
    if keep_installed or _shared_components(framework):
        return []
    component = framework.component
    paths = (
        component.framework_dir,
        component.state_dir,
        component.logs_dir,
        component.cache_dir,
        component.generated_dir,
    )
    roots = list(dict.fromkeys([project_cfg.BASE_DIR, *(Path(root) for root in other_roots)]))
    base = project_cfg.BASE_DIR.resolve()
    pairs: list[tuple[Path, Path]] = []
    for path in paths:
        try:
            relative = path.resolve().relative_to(base)
        except ValueError:
            continue
        for root in roots:
            candidate = root.resolve() / relative
            if candidate.exists():
                pairs.append((candidate, root.resolve()))
    kept: list[tuple[Path, Path]] = []
    for path, root in pairs:
        if any(path != other and path.is_relative_to(other) for other, _ in pairs):
            continue
        kept.append((path, root))
    return sorted(kept)


def _retire_edits(framework: _Framework, tools: list[str], reason: str) -> dict[Path, str]:
    llm_tools = [name for name in tools if framework_catalog.llm_engine_for_tool(name) is not None]
    if llm_tools:
        raise ValueError(
            "LLM engine active state is owned by inference_engines.yaml; change its status, cause and revisit: "
            + ", ".join(llm_tools)
        )
    path = deactivated.RECORDS_PATH
    updated = _deactivation_append(path.read_text(encoding="utf-8"), dict.fromkeys(tools, reason))
    return {path: updated}


def _retire(framework: _Framework, reason: str, apply: bool, keep_installed: bool, other_roots: list[str]) -> int:
    tools = _active_tools(framework)
    if not tools:
        print(f"[FAIL] No active catalog rows for {framework.key}")
        return 1
    edits = _retire_edits(framework, tools, reason)
    archives = _retire_archives(framework, other_roots, keep_installed)
    _print_plan(framework, edits)
    print(render_table([[tool, reason] for tool in tools], ("deactivate tool", "reason")))
    if archives:
        print(render_table([[display_path(path)] for path, _ in archives], ("archive",)))
    if not apply:
        print("[NEXT] --apply records deactivation, archives installed paths and regenerates pages")
        return 0
    for path, updated in edits.items():
        atomic.write_text(path, updated)
        print(f"[OK] edited {display_path(path)}")
    for path, root in archives:
        destination = archive_path(path, root, f"retired framework component: {framework.key} ({reason})")
        if destination is not None:
            print(f"[OK] archived {display_path(path)} -> {display_path(destination)}")
    status = _regenerate()
    mentions = _mentions(framework)
    print(f"[INFO] Tracked mentions: {len(mentions)}")
    _print_mentions(mentions)
    return status


def _where(framework: _Framework, files: list[Path] | None = None) -> int:
    _print_plan(framework, _text_edits(framework))
    rows = _mentions(framework, files)
    print(f"[INFO] Tracked mentions: {len(rows)}")
    _print_mentions(rows)
    return 0


def _remove(framework: _Framework, apply: bool, keep_source: bool, keep_models: bool, keep_installed: bool) -> int:
    edits = _text_edits(framework)
    archives = _archive_list(framework, not keep_source, not keep_installed)
    _print_plan(framework, edits)
    if archives:
        print(render_table([[display_path(path)] for path, _ in archives], ("archive",)))
    if not apply:
        print("[NEXT] --apply edits files, archives framework paths and retires matching models")
        return 0
    return _apply(framework, edits, archives, keep_models)


def main(argv: list[str] | None = None, *, tracked: Callable[[], list[Path]] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    where = sub.add_parser("where", help="List component, updater, model, source and tracked references")
    where.add_argument("key")
    remove = sub.add_parser("remove", help="Plan or apply removal of one framework component")
    remove.add_argument("key")
    remove.add_argument("--apply", action="store_true", help="Edit files, archive paths and retire models")
    remove.add_argument("--keep-source", action="store_true", help="Leave framework-specific source paths in place")
    remove.add_argument("--keep-models", action="store_true", help="Leave catalog models in place")
    remove.add_argument("--keep-installed", action="store_true", help="Leave installed framework and state paths")
    retire = sub.add_parser("retire", help="Deactivate catalog rows and archive installs while keeping reinstall")
    retire.add_argument("key")
    retire.add_argument("--reason", required=True, help="Why routine updates and installs are skipped")
    retire.add_argument("--apply", action="store_true", help="Edit the registry and archive installed paths")
    retire.add_argument("--keep-installed", action="store_true", help="Leave installed framework and state paths")
    retire.add_argument("--other-root", action="append", default=[], help="Second checkout root to archive from")
    args = parser.parse_args(argv)
    framework = _resolve(args.key)
    if args.command == "where":
        return _where(framework, None if tracked is None else tracked())
    if args.command == "retire":
        return _retire(framework, args.reason, args.apply, args.keep_installed, args.other_root)
    return _remove(framework, args.apply, args.keep_source, args.keep_models, args.keep_installed)


if __name__ == "__main__":
    raise SystemExit(main())
