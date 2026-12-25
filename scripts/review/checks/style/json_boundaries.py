"""JSON boundaries: parsed JSON is unknown until narrowed by `isinstance` before container access.

A result from `json.loads`, `json.load` or a response `.json()` may not be indexed, read through a
mapping method or iterated before an `isinstance` check on the same value. The tests tree is exempt
because fixture payloads are controlled by the test.
"""

import ast
from pathlib import Path

from scripts.review.checks import source_findings
from scripts.shared.io.paths import display_path


def _json_modules(tree: ast.AST) -> set[str]:
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "json"
    }


def _unwrap(node: ast.AST) -> ast.AST:
    return node.value if isinstance(node, ast.Await) else node


def _is_parse_call(node: ast.AST, modules: set[str]) -> bool:
    call = _unwrap(node)
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return False
    function = call.func
    if function.attr in ("loads", "load"):
        return isinstance(function.value, ast.Name) and function.value.id in modules
    return function.attr == "json" and not call.args and not call.keywords


def _assignment_lines(nodes: list[ast.AST], modules: set[str]) -> dict[str, int]:
    lines: dict[str, int] = {}
    for node in nodes:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = node.value
        if value is None:
            continue
        if isinstance(value, ast.IfExp):
            if not (_is_parse_call(value.body, modules) or _is_parse_call(value.orelse, modules)):
                continue
        elif not _is_parse_call(value, modules):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name):
                lines[target.id] = node.lineno
    return lines


def _scope_nodes(scope: ast.AST) -> list[ast.AST]:
    body = getattr(scope, "body", [])
    nodes: list[ast.AST] = []

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            nodes.append(child)
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            walk(child)

    for statement in body:
        nodes.append(statement)
        if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            walk(statement)
    return nodes


def _parents(nodes: list[ast.AST]) -> dict[ast.AST, ast.AST]:
    parent: dict[ast.AST, ast.AST] = {}
    present = set(nodes)
    for node in nodes:
        for child in ast.iter_child_nodes(node):
            if child in present:
                parent[child] = node
    return parent


def _is_direct_access(nodes: list[ast.AST], node: ast.AST, parents: dict[ast.AST, ast.AST], modules: set[str]) -> bool:
    if not _is_parse_call(node, modules):
        return False
    parent = parents.get(node)
    while isinstance(parent, ast.Await):
        parent = parents.get(parent)
    if isinstance(parent, ast.Attribute):
        return True
    if isinstance(parent, ast.Subscript):
        return True
    if isinstance(parent, ast.Assign):
        targets = parent.targets
        value = _unwrap(parent.value)
        if value is node and any(isinstance(target, ast.Name) for target in targets):
            return False
    if isinstance(parent, ast.AnnAssign):
        return False
    if isinstance(parent, ast.IfExp):
        control = parents.get(parent)
        if isinstance(control, (ast.Assign, ast.AnnAssign)):
            return False
    return False


def _guards(nodes: list[ast.AST]) -> dict[str, list[int]]:
    guards: dict[str, list[int]] = {}
    for node in nodes:
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "isinstance"):
            continue
        if node.args and isinstance(node.args[0], ast.Name):
            guards.setdefault(node.args[0].id, []).append(node.lineno)
    return guards


def _uses(nodes: list[ast.AST], variable: str, assigned: int, guards: dict[str, list[int]]) -> list[tuple[int, str]]:
    valid = [line for line in guards.get(variable, []) if line >= assigned]
    first_guard = min(valid) if valid else 10**9
    found: list[tuple[int, str]] = []
    for node in nodes:
        line = getattr(node, "lineno", 0)
        if not line or line <= assigned or line >= first_guard:
            continue
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == variable:
            found.append((line, f"{variable}.{node.attr}"))
        elif isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == variable:
            found.append((line, f"{variable} index"))
        elif isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.iter, ast.Name) and node.iter.id == variable:
            found.append((line, f"{variable} loop"))
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for generator in node.generators:
                if isinstance(generator.iter, ast.Name) and generator.iter.id == variable:
                    found.append((getattr(generator.iter, "lineno", 0), f"{variable} comprehension"))
    return found


def _scope_findings(scope: ast.AST, relative: str, lines: list[str], modules: set[str]) -> list[tuple[str, int, str]]:
    nodes = _scope_nodes(scope)
    parents = _parents(nodes)
    found: list[tuple[str, int, str]] = []
    for node in nodes:
        if _is_direct_access(nodes, node, parents, modules):
            line = getattr(node, "lineno", 0)
            source = lines[line - 1].strip()[:80] if 0 < line <= len(lines) else ""
            found.append((relative, line, f"chained JSON access: {source}"))
    assignments = _assignment_lines(nodes, modules)
    guards = _guards(nodes)
    for variable, assigned in assignments.items():
        for line, detail in _uses(nodes, variable, assigned, guards):
            found.append((relative, line, f"unguarded JSON {detail}"))
    return found


def _json_boundaries(path: Path) -> list[tuple[str, int, str]]:
    """Unguarded JSON container accesses in one Python module."""
    relative = display_path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = text.splitlines()
    modules = _json_modules(tree)
    scopes = [tree, *(node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))]
    return [finding for scope in scopes for finding in _scope_findings(scope, relative, lines, modules)]


def _findings(paths: list[Path] | None = None, *, root: Path | None = None) -> list[tuple[str, int, str]]:
    """Every unguarded JSON container access outside the tests tree."""
    unique: dict[tuple[str, int, str], None] = {}
    for relative, line, detail in source_findings.scan(_json_boundaries, paths, root=root):
        unique.setdefault((relative, line, detail), None)
    return list(unique)


def main(argv: list[str] | None = None) -> int:
    return source_findings.report(
        argv, __doc__ or "", "access", "JSON boundaries", "unguarded JSON access(es) outside the tests tree", _findings
    )


if __name__ == "__main__":
    raise SystemExit(main())
