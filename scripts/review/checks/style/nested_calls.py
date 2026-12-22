"""Fail deep call chains built from this repo's own functions.

A chain like `outer(inner(innermost(x)))` hides which call contributes what, and the
fix is naming an intermediate, so the gate fails on a chain instead of listing it
for review. Only direct argument nesting counts, idiomatic wrappers such as
`print` and `str` never count toward depth, and at least two calls in the chain must
resolve to functions defined or imported here.
wrappers every Python codebase nests idiomatically, so they never count toward a chain
"""

import ast

from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_targets
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
from scripts.shared.tables import render_table

IDIOMATIC = frozenset(
    {
        "print",
        "str",
        "int",
        "float",
        "bool",
        "len",
        "repr",
        "sorted",
        "list",
        "dict",
        "set",
        "tuple",
        "Path",
        "type",
        "isinstance",
        "getattr",
        "setattr",
        "hasattr",
        "min",
        "max",
        "sum",
        "abs",
        "round",
        "enumerate",
        "zip",
        "range",
        "open",
    }
)
MIN_CHAIN = 3
MIN_DEFINED = 2


def _func_name(node: ast.Call) -> str | None:
    """The called name for a plain `name(...)` call, else None."""
    return node.func.id if isinstance(node.func, ast.Name) else None


def _chain(node: ast.Call) -> list[str | None]:
    """Direct argument call chain through `node`, outermost first."""
    names = [_func_name(node)]
    calls = [arg for arg in (*node.args, *(kw.value for kw in node.keywords)) if isinstance(arg, ast.Call)]
    if calls:
        names.extend(max((_chain(call) for call in calls), key=len))
    return names


def _resolved_names(tree: ast.Module) -> set[str]:
    """Functions defined in this file plus names imported from this repo."""
    resolved: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            resolved.add(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("scripts"):
            resolved.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("scripts"):
                    resolved.add(alias.asname or alias.name.split(".")[0])
    return resolved


def _candidates(path) -> list[tuple[int, str]]:
    """(line, chain) for every call chain three deep with two repo-defined calls."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    resolved = _resolved_names(tree)
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        effective = [name for name in _chain(node) if name not in IDIOMATIC]
        defined = sum(1 for name in effective if name in resolved)
        if len(effective) >= MIN_CHAIN and defined >= MIN_DEFINED:
            shown = " -> ".join(str(name) for name in effective[:6])
            found.append((getattr(node, "lineno", 0), shown))
    return [(line, chain_text) for line, chain_text in found]


def main(paths: list[str] | None = None) -> int:
    """List deep repo-defined call chains and fail when any remain."""
    targets = check_targets(paths, (".py",)) if paths else check_targets(None, (".py",))
    found = []
    for path in targets:
        relative = REVIEW.relative(path)
        found.extend((relative, line, chain_text) for line, chain_text in _candidates(path))
    if found:
        print(
            render_table(
                [
                    [relative, str(line), f"nested calls: {chain_text}"]
                    for relative, line, chain_text in found[:MAX_REPORTED]
                ],
                ("file", "line", "finding"),
            )
        )
    if len(found) > MAX_REPORTED:
        saved = save_findings(
            [f"{relative}:{line}: nested calls: {chain_text}" for relative, line, chain_text in found]
        )
        print(
            f"[WARN] {len(found) - MAX_REPORTED} more candidate(s) not shown; full list of {len(found)}: "
            f"{display_path(saved)}"
        )
    if found:
        print(f"[FAIL] Nested calls: {len(found)} candidate(s) must be named intermediates")
        return 1
    print("[OK] Nested calls: 0 candidate(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
