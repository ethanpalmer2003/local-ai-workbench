"""Report module functions whose public or private visibility disagrees with their callers.

A top-level function with no production caller outside its own module needs no public name.
A private function imported or reached through a module attribute from another production module
needs a public name or a move to that caller's owner. Test references are evidence, not a reason for
a public name. `main` and names listed in `__all__` stay public. This report changes nothing.
"""

import argparse
import ast
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.review.audit.inventory_code import maintained_python
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared.tables import render_table


class FunctionInfo(NamedTuple):
    """One top-level production function and its declared visibility."""

    module: str
    relative: str
    name: str
    line: int
    public: bool


class Mismatch(NamedTuple):
    """One function visibility candidate with the reason it was listed."""

    relative: str
    line: int
    function: str
    declared: str
    suggestion: str
    evidence: str


class _Source(NamedTuple):
    module: str
    relative: str
    tree: ast.Module
    package: bool


class _Catalog(NamedTuple):
    functions: list[FunctionInfo]
    by_module: dict[str, set[str]]
    exports: dict[str, set[str]]


def _relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(project_cfg.BASE_DIR.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _module_name(path: Path) -> tuple[str, bool]:
    """The dotted import name behind one file and whether it is a package initializer."""
    relative = path.resolve().relative_to(project_cfg.BASE_DIR.resolve())
    parts = list(relative.with_suffix("").parts)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    return ".".join(parts), package


def _parse(path: Path) -> _Source | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
        module, package = _module_name(path)
    except (OSError, SyntaxError, ValueError):
        return None
    return _Source(module, _relative(path), tree, package)


def _parsed(files: list[Path]) -> list[_Source]:
    sources: list[_Source] = []
    for path in files:
        source = _parse(path)
        if source is not None:
            sources.append(source)
    return sources


def _exports(tree: ast.Module) -> set[str]:
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, (ast.List, ast.Tuple)):
            continue
        if not any(isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets):
            continue
        return {
            item.value for item in node.value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str)
        }
    return set()


def _from_module(source: _Source, node: ast.ImportFrom) -> str | None:
    if node.level == 0:
        return node.module or ""
    parts = source.module.split(".") if source.package else source.module.split(".")[:-1]
    keep = len(parts) - (node.level - 1)
    if keep < 0:
        return None
    base = parts[:keep]
    if node.module:
        base.append(node.module)
    return ".".join(base)


def _dotted(node: ast.AST, aliases: dict[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value, aliases)
        return f"{base}.{node.attr}" if base else None
    return None


def _loaded_names(tree: ast.Module) -> set[str]:
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}


def _add_imports(node: ast.Import, aliases: dict[str, str]) -> None:
    for alias in node.names:
        local = alias.asname or alias.name.split(".")[0]
        aliases[local] = alias.name if alias.asname else alias.name.split(".")[0]


def _add_from_imports(
    module: str,
    names: list[ast.alias],
    module_names: set[str],
    functions: dict[str, set[str]],
    used: set[str],
    aliases: dict[str, str],
) -> set[tuple[str, str]]:
    refs: set[tuple[str, str]] = set()
    for alias in names:
        if alias.name == "*":
            refs.update((module, name) for name in functions.get(module, set()))
            continue
        local = alias.asname or alias.name
        candidate = f"{module}.{alias.name}" if module else alias.name
        if candidate in module_names:
            aliases[local] = candidate
        elif local in used:
            refs.add((module, alias.name))
    return refs


def _import_bindings(
    source: _Source, module_names: set[str], functions: dict[str, set[str]], used: set[str]
) -> tuple[dict[str, str], set[tuple[str, str]]]:
    aliases: dict[str, str] = {}
    refs: set[tuple[str, str]] = set()
    for node in ast.walk(source.tree):
        if isinstance(node, ast.Import):
            _add_imports(node, aliases)
        elif isinstance(node, ast.ImportFrom) and (module := _from_module(source, node)) is not None:
            refs.update(_add_from_imports(module, node.names, module_names, functions, used, aliases))
    return aliases, refs


def _attribute_refs(tree: ast.Module, aliases: dict[str, str], functions: dict[str, set[str]]) -> set[tuple[str, str]]:
    refs: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        dotted = _dotted(node, aliases)
        if not dotted or "." not in dotted:
            continue
        module, _, name = dotted.rpartition(".")
        if name in functions.get(module, set()):
            refs.add((module, name))
    return refs


def _source_refs(source: _Source, module_names: set[str], functions: dict[str, set[str]]) -> set[tuple[str, str]]:
    aliases, refs = _import_bindings(source, module_names, functions, _loaded_names(source.tree))
    refs |= _attribute_refs(source.tree, aliases, functions)
    return {ref for ref in refs if ref[1] in functions.get(ref[0], set())}


def _production_functions(sources: list[_Source]) -> _Catalog:
    functions: list[FunctionInfo] = []
    by_module: dict[str, set[str]] = defaultdict(set)
    exports: dict[str, set[str]] = {}
    for source in sources:
        for node in source.tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            functions.append(
                FunctionInfo(source.module, source.relative, node.name, node.lineno, not node.name.startswith("_"))
            )
            by_module[source.module].add(node.name)
        exports[source.module] = _exports(source.tree)
    return _Catalog(functions, dict(by_module), exports)


def _references(
    sources: list[_Source], module_names: set[str], functions: dict[str, set[str]]
) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for source in sources:
        for target in _source_refs(source, module_names, functions):
            if target[0] != source.module:
                found[target].add(source.relative)
    return dict(found)


def _caller_text(callers: list[str]) -> str:
    shown = ", ".join(callers[:3])
    return shown if len(callers) <= 3 else f"{shown}, +{len(callers) - 3} more"


def _mismatches(
    functions: list[FunctionInfo],
    exports: dict[str, set[str]],
    production_refs: dict[tuple[str, str], set[str]],
    test_refs: dict[tuple[str, str], set[str]],
) -> list[Mismatch]:
    rows: list[Mismatch] = []
    for info in functions:
        key = (info.module, info.name)
        if info.name == "main" or info.name in exports.get(info.module, set()):
            continue
        production = sorted(production_refs.get(key, set()))
        tests = sorted(test_refs.get(key, set()))
        if info.public and not production:
            evidence = "no external caller"
            if tests:
                evidence += f", {len(tests)} test file(s)"
            rows.append(Mismatch(info.relative, info.line, info.name, "public", "make private", evidence))
        elif not info.public and production:
            rows.append(
                Mismatch(info.relative, info.line, info.name, "private", "make public", _caller_text(production))
            )
    return rows


def _selected_paths(values: list[str], production_files: list[Path]) -> set[Path] | None:
    if not values:
        return None
    base = project_cfg.BASE_DIR.resolve()
    selected: set[Path] = set()
    for value in values:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = base / candidate
        candidate = candidate.resolve()
        if not candidate.exists():
            raise FileNotFoundError(value)
        if candidate.is_dir():
            selected.update(path.resolve() for path in production_files if path.resolve().is_relative_to(candidate))
        elif candidate.is_file():
            selected.add(candidate)
    return selected


def main(argv: list[str] | None = None) -> int:
    """Print visibility mismatches for production module functions. Never edits or fails on a candidate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="*", help="files or folders to report (classification scans all production modules)"
    )
    args = parser.parse_args(argv)
    production_files = list(maintained_python(project_cfg.SCRIPTS_DIR))
    try:
        selected = _selected_paths(args.paths, production_files)
    except FileNotFoundError as error:
        print(f"[FAIL] Visibility audit: no such path: {error}")
        return 1
    production_sources = _parsed(production_files)
    test_files = list(maintained_python(project_cfg.TESTS_DIR)) if project_cfg.TESTS_DIR.is_dir() else []
    test_sources = _parsed(test_files)
    module_names = {source.module for source in production_sources}
    functions, by_module, exports = _production_functions(production_sources)
    production_refs = _references(production_sources, module_names, by_module)
    test_refs = _references(test_sources, module_names, by_module)
    rows = _mismatches(functions, exports, production_refs, test_refs)
    if selected is not None:
        base = project_cfg.BASE_DIR.resolve()
        rows = [row for row in rows if (base / row.relative).resolve() in selected]
    public = sum(1 for info in functions if info.public)
    private = len(functions) - public
    tested_private = sum(1 for info in functions if not info.public and test_refs.get((info.module, info.name)))
    if not rows:
        print(
            f"[OK] visibility audit: functions={len(functions)} public={public} private={private} "
            f"test_referenced_private={tested_private} mismatches=0"
        )
        return 0
    make_private = sum(1 for row in rows if row.suggestion == "make private")
    make_public = len(rows) - make_private
    table = [[row.relative, str(row.line), row.function, row.declared, row.suggestion, row.evidence] for row in rows]
    print(render_table(table[:MAX_REPORTED], ("file", "line", "function", "declared", "suggestion", "evidence")))
    if len(rows) > MAX_REPORTED:
        print(f"[WARN] Visibility audit: {len(rows) - MAX_REPORTED} further mismatch(es); pass paths to narrow")
    print(
        f"[INFO] visibility functions: public={public} private={private} test_referenced_private={tested_private} "
        f"make_private={make_private} make_public={make_public}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
