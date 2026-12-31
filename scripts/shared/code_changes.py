"""Which changed paths carry a code change, answered from source rather than from text."""

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import GitError
from scripts.shared.import_graph import ast_parse_text_or_file
from scripts.shared.io.changes import head_texts, index_texts, upstream_texts

type TextReader = Callable[[list[str], Path | None], Mapping[str, str]]


@dataclass(frozen=True)
class TextSources:
    upstream: TextReader | None = None
    head: TextReader | None = None
    index: TextReader | None = None


def _python_code_changed(paths: list[str], root: Path | None = None, *, sources: TextSources | None = None) -> bool:
    """Whether any changed Python file carries a code change. A document or config path never counts.

    The pre-push stage asks this, so a push that only edits Markdown, a batch file or configuration runs
    nothing, as it always did, and a `.py` edit that only touches prose stays cheap as well.

    Filter first, so a prose-only push never pays for a git read.
    """
    return bool(_paths_with_code_changes([path for path in paths if path.endswith(".py")], root, sources=sources))


def _paths_with_code_changes(
    paths: list[str], root: Path | None = None, staged: bool = False, *, sources: TextSources | None = None
) -> list[str]:
    """The changed Python paths that carry a code change. A Python prose-only edit is left out."""
    active = TextSources() if sources is None else sources
    python_paths = [path for path in paths if path.endswith(".py")]
    if not python_paths:
        return []
    base = root or project_cfg.BASE_DIR
    readable = [path for path in python_paths if (base / path).is_file()]
    if staged:
        return _staged_code_changes(python_paths, readable, root, active)
    read_upstream = upstream_texts if active.upstream is None else active.upstream
    try:
        previous = read_upstream(readable, root)
    except GitError:
        previous = {}
    return [path for path in python_paths if _code_changed_since_upstream(path, previous.get(path), root)]


def _staged_code_changes(paths: list[str], readable: list[str], root: Path | None, sources: TextSources) -> list[str]:
    """The commit-stage verdict: `HEAD`'s copy against the index's copy, so an unstaged edit cannot count.

    Both copies come from git, so the working tree is never read. A path the index no longer holds is a
    deletion, and a path absent from `readable` is not on disk, and both are a change. `paths` holds only
    Python paths, filtered by the caller.
    """
    read_head = head_texts if sources.head is None else sources.head
    read_index = index_texts if sources.index is None else sources.index
    try:
        before = read_head(readable, root)
        after = read_index(readable, root)
    except GitError:
        return list(paths)
    return [
        path
        for path in paths
        if path not in readable
        or path not in after
        or _code_changed_since_upstream(path, before.get(path), None, after[path])
    ]


class SymbolFacts(NamedTuple):
    """The code dump and referenced names of one top-level symbol."""

    dump: str
    refs: frozenset[str]


def _top_level_symbol_changes(
    paths: list[str], root: Path | None = None, staged: bool = False, *, sources: TextSources | None = None
) -> dict[str, set[str] | None]:
    """Changed top-level symbol names per Python path, or None when a path needs a module-level walk.

    Assignments, functions and classes name the symbols that changed. Imports and executable top-level
    statements return None because their side effects reach every importer.
    """
    active = TextSources() if sources is None else sources
    python_paths = [path for path in paths if path.endswith(".py")]
    base = root or project_cfg.BASE_DIR
    readable = [path for path in python_paths if (base / path).is_file()]
    if staged:
        read_before = head_texts if active.head is None else active.head
        read_after = index_texts if active.index is None else active.index
        try:
            before = read_before(readable, root)
            after = read_after(readable, root)
        except GitError:
            return dict.fromkeys(python_paths)
        return {
            path: _symbol_changes(before.get(path), after.get(path)) if path in readable and path in after else None
            for path in python_paths
        }
    read_before = upstream_texts if active.upstream is None else active.upstream
    try:
        before = read_before(readable, root)
    except GitError:
        return dict.fromkeys(python_paths)
    changes: dict[str, set[str] | None] = {}
    for path in python_paths:
        try:
            current = (base / path).read_text(encoding="utf-8")
        except OSError:
            changes[path] = None
            continue
        changes[path] = _symbol_changes(before.get(path), current)
    return changes


def _symbol_changes(previous: str | None, current: str | None) -> set[str] | None:
    """Changed top-level symbols, expanded through same-module references, or None for a module walk."""
    if not previous or current is None:
        return None
    before = ast_parse_text_or_file(previous)
    after = ast_parse_text_or_file(current)
    if before is None or after is None:
        return None
    old_symbols, old_other = _symbol_shape(before)
    new_symbols, new_other = _symbol_shape(after)
    if old_other != new_other:
        return None
    changed = {
        name for name in old_symbols.keys() | new_symbols.keys() if old_symbols.get(name) != new_symbols.get(name)
    }
    if not changed:
        return None
    return _dependent_symbols(changed, new_symbols)


def _dependent_symbols(changed: set[str], symbols: dict[str, SymbolFacts]) -> set[str]:
    """Expand changed names to same-module symbols that reference them."""
    result = set(changed)
    while True:
        extra = {name for name, facts in symbols.items() if name not in result and facts.refs & result}
        if not extra:
            return result
        result.update(extra)


def _symbol_shape(tree: ast.Module) -> tuple[dict[str, SymbolFacts], list[str]]:
    """Top-level symbols keyed by name, plus every other top-level statement dump."""
    symbols: dict[str, SymbolFacts] = {}
    other: list[str] = []
    for node in tree.body:
        if _is_docstring(node):
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols[node.name] = SymbolFacts(_shape_dump(node), _node_references(node))
        elif isinstance(node, ast.Assign) and all(isinstance(target, ast.Name) for target in node.targets):
            facts = SymbolFacts(_shape_dump(node), _node_references(node))
            for target in node.targets:
                if isinstance(target, ast.Name):
                    symbols[target.id] = facts
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            symbols[node.target.id] = SymbolFacts(_shape_dump(node), _node_references(node))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            facts = SymbolFacts(_shape_dump(node), _node_references(node))
            for name in _import_names(node):
                symbols[name] = facts
        else:
            other.append(ast.dump(node))
    return symbols, other


def _import_names(node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [alias.asname or alias.name for alias in node.names]
    return [alias.asname or alias.name.split(".")[0] for alias in node.names]


def _shape_dump(node: ast.stmt) -> str:
    return _dump_without_docstrings(ast.Module(body=[node], type_ignores=[]))


def _node_references(node: ast.AST) -> frozenset[str]:
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
        elif isinstance(child, ast.Attribute):
            names.add(child.attr)
    return frozenset(names)


def _code_changed_since_upstream(
    path: str, previous_source: str | None, root: Path | None = None, current_source: str | None = None
) -> bool:
    """Return whether a file's code differs from `previous_source`, comments, docstrings and layout aside."""
    if not path.endswith(".py"):
        return True
    current = current_source if current_source is not None else (root or project_cfg.BASE_DIR) / path
    if current is None or (isinstance(current, Path) and not current.is_file()):
        return True
    if not previous_source:
        return True
    committed = ast_parse_text_or_file(previous_source)
    working = ast_parse_text_or_file(current)
    if committed is None or working is None:
        return True
    return _dump_without_docstrings(committed) != _dump_without_docstrings(working)


def _dump_without_docstrings(tree: ast.Module) -> str:
    """Return the AST dump of `tree` with its docstrings removed, mutating `tree` in place."""
    scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, scopes) or not node.body:
            continue
        if _is_docstring(node.body[0]):
            node.body = node.body[1:] or [ast.Pass()]
    return ast.dump(tree)


def _is_docstring(statement: ast.stmt) -> bool:
    """Whether a statement is a bare string, which is how a docstring is stored.

    A docstring is an expression statement whose value is a constant...

    ...and that constant is a string, not a number or `None`.
    """
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Constant):
        return False
    return isinstance(statement.value.value, str)
