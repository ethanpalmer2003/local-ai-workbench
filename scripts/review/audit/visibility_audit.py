"""Check module functions whose private visibility is reached from another production module.

A private function imported or reached through a module attribute from another production module
fails the check and needs a public name or a move to that caller's owner. A public function with no
production caller outside its own module is only a warning. Test references are evidence, not a
reason for a public name. `main` and names listed in `__all__` stay public. The check changes nothing.
"""

import argparse
import ast
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared import file_sets
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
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


class _Namespaces(NamedTuple):
    attrs: dict[str, dict[str, str]]
    reexports: dict[str, dict[str, tuple[str, str]]]


class _Context(NamedTuple):
    module_names: set[str]
    functions: dict[str, set[str]]
    module_attrs: dict[str, dict[str, str]]
    module_reexports: dict[str, dict[str, tuple[str, str]]]


class _Binding(NamedTuple):
    aliases: dict[str, str]
    refs: set[tuple[str, str]]


def _relative(path: Path, base: Path | None = None) -> str:
    root = project_cfg.BASE_DIR if base is None else base
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _module_name(path: Path, base: Path | None = None) -> tuple[str, bool]:
    """The dotted import name behind one file and whether it is a package initializer."""
    root = project_cfg.BASE_DIR if base is None else base
    relative = path.resolve().relative_to(root.resolve())
    parts = list(relative.with_suffix("").parts)
    package = parts[-1] == "__init__"
    if package:
        parts.pop()
    return ".".join(parts), package


def _parse(path: Path, base: Path | None = None) -> _Source | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
        module, package = _module_name(path, base)
    except (OSError, SyntaxError, ValueError):
        return None
    return _Source(module, _relative(path, base), tree, package)


def _parsed(files: list[Path], base: Path | None = None) -> list[_Source]:
    sources: list[_Source] = []
    for path in files:
        source = _parse(path, base)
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


def _raw_dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _raw_dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _dynamic_module(node: ast.AST, module_names: set[str]) -> str | None:
    if not isinstance(node, ast.Call) or not node.args:
        return None
    argument = node.args[0]
    if not (isinstance(argument, ast.Constant) and isinstance(argument.value, str) and argument.value in module_names):
        return None
    name = _raw_dotted(node.func)
    if not name or name.rsplit(".", 1)[-1] not in {"_load", "import_module", "__import__"}:
        return None
    return argument.value


def _add_imports(node: ast.Import, aliases: dict[str, str]) -> None:
    for alias in node.names:
        local = alias.asname or alias.name.split(".")[0]
        aliases[local] = alias.name if alias.asname else alias.name.split(".")[0]


def _add_from_imports(
    module: str, names: list[ast.alias], module_names: set[str], functions: dict[str, set[str]], aliases: dict[str, str]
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
        else:
            refs.add((module, alias.name))
    return refs


def _import_bindings(source: _Source, module_names: set[str], functions: dict[str, set[str]]) -> _Binding:
    aliases: dict[str, str] = {}
    refs: set[tuple[str, str]] = set()
    for node in ast.walk(source.tree):
        if isinstance(node, ast.Import):
            _add_imports(node, aliases)
        elif isinstance(node, ast.ImportFrom) and (module := _from_module(source, node)) is not None:
            refs.update(_add_from_imports(module, node.names, module_names, functions, aliases))
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            module = _dynamic_module(node.value, module_names)
            if module:
                aliases[node.targets[0].id] = module
    return _Binding(aliases, refs)


def _bindings(sources: list[_Source], module_names: set[str], functions: dict[str, set[str]]) -> dict[str, _Binding]:
    return {source.relative: _import_bindings(source, module_names, functions) for source in sources}


def _namespaces(sources: list[_Source], module_names: set[str]) -> _Namespaces:
    attrs: dict[str, dict[str, str]] = {}
    reexports: dict[str, dict[str, tuple[str, str]]] = {}
    for source in sources:
        source_attrs: dict[str, str] = {}
        source_reexports: dict[str, tuple[str, str]] = {}
        for node in source.tree.body:
            if isinstance(node, ast.ImportFrom) and (module := _from_module(source, node)) is not None:
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    candidate = f"{module}.{alias.name}" if module else alias.name
                    if candidate in module_names:
                        source_attrs[local] = candidate
                    else:
                        source_reexports[local] = (module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    local = alias.asname or alias.name.split(".")[0]
                    target = alias.name if alias.asname else alias.name.split(".")[0]
                    if target in module_names:
                        source_attrs[local] = target
        attrs[source.module] = source_attrs
        reexports[source.module] = source_reexports
    return _Namespaces(attrs, reexports)


def _resolve_surface(
    value: str, module_names: set[str], module_attrs: dict[str, dict[str, str]]
) -> tuple[str, str] | None:
    parts = value.split(".")
    for cut in range(len(parts), 0, -1):
        prefix = ".".join(parts[:cut])
        if prefix not in module_names:
            continue
        current = prefix
        remaining = parts[cut:]
        if not remaining:
            return None
        while len(remaining) > 1:
            next_module = module_attrs.get(current, {}).get(remaining[0])
            if next_module is None:
                return None
            current = next_module
            remaining = remaining[1:]
        return current, remaining[0]
    return None


def _resolve_reference(
    surface: tuple[str, str], module_reexports: dict[str, dict[str, tuple[str, str]]]
) -> tuple[str, str]:
    module, name = surface
    return module_reexports.get(module, {}).get(name, surface)


def _escaped_modules(sources: list[_Source], bindings: dict[str, _Binding]) -> set[str]:
    escaped: set[str] = set()
    for source in sources:
        aliases = bindings[source.relative].aliases
        bases: set[int] = set()
        loads: list[tuple[int, str]] = []
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                bases.add(id(node.value))
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in aliases:
                loads.append((id(node), node.id))
        for node_id, name in loads:
            if node_id not in bases:
                escaped.add(aliases[name])
    return escaped


def _attribute_refs(tree: ast.Module, aliases: dict[str, str], context: _Context) -> set[tuple[str, str]]:
    refs: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        dynamic = _dynamic_module(node.value, context.module_names)
        if dynamic:
            target = _resolve_reference((dynamic, node.attr), context.module_reexports)
            if target[1] in context.functions.get(target[0], set()):
                refs.add(target)
            continue
        dotted = _dotted(node, aliases)
        if not dotted or "." not in dotted:
            continue
        surface = _resolve_surface(dotted, context.module_names, context.module_attrs)
        if surface is None:
            continue
        target = _resolve_reference(surface, context.module_reexports)
        if target[1] in context.functions.get(target[0], set()):
            refs.add(target)
    return refs


def _source_refs(source: _Source, context: _Context, binding: _Binding | None = None) -> set[tuple[str, str]]:
    active = _import_bindings(source, context.module_names, context.functions) if binding is None else binding
    refs = set(active.refs) | _attribute_refs(source.tree, active.aliases, context)
    return {ref for ref in refs if ref[1] in context.functions.get(ref[0], set())}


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
    sources: list[_Source], context: _Context, bindings: dict[str, _Binding]
) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = defaultdict(set)
    for source in sources:
        for target in _source_refs(source, context, bindings[source.relative]):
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
    escaped_modules: set[str],
) -> list[Mismatch]:
    rows: list[Mismatch] = []
    for info in functions:
        key = (info.module, info.name)
        if info.name == "main" or info.name in exports.get(info.module, set()):
            continue
        production = sorted(production_refs.get(key, set()))
        tests = sorted(test_refs.get(key, set()))
        if info.public and not production and info.module not in escaped_modules:
            evidence = "no external caller"
            if tests:
                evidence += f", {len(tests)} test file(s)"
            rows.append(Mismatch(info.relative, info.line, info.name, "public", "make private", evidence))
        elif not info.public and production:
            rows.append(
                Mismatch(info.relative, info.line, info.name, "private", "make public", _caller_text(production))
            )
    return rows


def _selected_paths(values: list[str], production_files: list[Path], base: Path | None = None) -> set[Path] | None:
    if not values:
        return None
    root = project_cfg.BASE_DIR.resolve() if base is None else base.resolve()
    selected: set[Path] = set()
    for value in values:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.exists():
            raise FileNotFoundError(value)
        if candidate.is_dir():
            selected.update(path.resolve() for path in production_files if path.resolve().is_relative_to(candidate))
        elif candidate.is_file():
            selected.add(candidate)
    return selected


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    """Check visibility mismatches for production module functions. Never edits."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="*", help="files or folders to check (classification scans all production modules)"
    )
    args = parser.parse_args(argv)
    base = project_cfg.BASE_DIR if root is None else root
    scripts_dir = base / "scripts"
    tests_dir = scripts_dir / "tests"
    production_files = [
        path
        for path in file_sets.files_under(scripts_dir, {".py"})
        if path.relative_to(scripts_dir).parts[0] != "tests"
    ]
    try:
        selected = _selected_paths(args.paths, production_files, base)
    except FileNotFoundError as error:
        print(f"[FAIL] Visibility: no such path: {error}")
        return 1
    production_sources = _parsed(production_files, base)
    test_files = list(file_sets.files_under(tests_dir, {".py"})) if tests_dir.is_dir() else []
    test_sources = _parsed(test_files, base)
    module_names = {source.module for source in production_sources}
    functions, by_module, exports = _production_functions(production_sources)
    namespaces = _namespaces(production_sources, module_names)
    context = _Context(module_names, by_module, namespaces.attrs, namespaces.reexports)
    all_sources = [*production_sources, *test_sources]
    bindings = _bindings(all_sources, module_names, by_module)
    escaped = _escaped_modules(all_sources, bindings)
    production_refs = _references(production_sources, context, bindings)
    test_refs = _references(test_sources, context, bindings)
    rows = _mismatches(functions, exports, production_refs, test_refs, escaped)
    if selected is not None:
        base_resolved = base.resolve()
        rows = [row for row in rows if (base_resolved / row.relative).resolve() in selected]
    public = sum(1 for info in functions if info.public)
    private = len(functions) - public
    tested_private = sum(1 for info in functions if not info.public and test_refs.get((info.module, info.name)))
    if not rows:
        print(
            f"[OK] Visibility: mismatches=0 functions={len(functions)} public={public} private={private} "
            f"test_referenced_private={tested_private}"
        )
        return 0
    make_private = sum(1 for row in rows if row.suggestion == "make private")
    make_public = len(rows) - make_private
    table = [[row.relative, str(row.line), row.function, row.declared, row.suggestion, row.evidence] for row in rows]
    print(render_table(table[:MAX_REPORTED], ("file", "line", "function", "declared", "suggestion", "evidence")))
    if len(rows) > MAX_REPORTED:
        saved = save_findings([" | ".join(cells) for cells in table])
        print(
            f"[WARN] Visibility: {len(rows) - MAX_REPORTED} further mismatch(es) not shown; "
            f"full list of {len(rows)}: {display_path(saved)}"
        )
    summary = (
        f"mismatches={len(rows)} make_private={make_private} make_public={make_public} "
        f"public={public} private={private} test_referenced_private={tested_private}"
    )
    if make_public:
        print(f"[FAIL] Visibility: {summary}")
        return 1
    print(f"[WARN] Visibility: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
