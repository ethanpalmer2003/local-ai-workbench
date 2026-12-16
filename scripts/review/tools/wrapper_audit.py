"""Report pass-through wrappers and tiny single-export modules for reader-load review.

A wrapper with one caller and one forwarding call adds a name without hiding a decision. A tiny
module with one public definition may still carry a named boundary, so this report gives a reader a
prompt rather than a gate failure.
"""

import ast
from collections import Counter

from scripts.shared.cli import report_scan
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path

ROOTS = ("scripts/config/", "scripts/launchers/", "scripts/review/", "scripts/shared/", "scripts/tools/")
TINY_MODULE_LINES = 30


def _arguments(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
    names = {arg.arg for arg in args}
    if node.args.vararg:
        names.add(node.args.vararg.arg)
    if node.args.kwarg:
        names.add(node.args.kwarg.arg)
    return names


def _forwarded_value(node: ast.AST | None, params: set[str]) -> bool:
    if isinstance(node, ast.Name):
        return node.id in params
    return isinstance(node, ast.Starred) and isinstance(node.value, ast.Name) and node.value.id in params


def _forwarding_call(node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.Call | None:
    """The single forwarding call when the body only returns it with its own arguments."""
    body = list(node.body)
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return) or not isinstance(body[0].value, ast.Call):
        return None
    call = body[0].value
    params = _arguments(node)
    if any(not _forwarded_value(arg, params) for arg in call.args):
        return None
    if any(
        not (keyword.arg is None and _forwarded_value(keyword.value, params))
        and not (keyword.arg is not None and isinstance(keyword.value, ast.Name) and keyword.value.id in params)
        for keyword in call.keywords
    ):
        return None
    return call


def _count_calls(trees: list[ast.Module]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for tree in trees:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                counts[node.func.id] += 1
            elif isinstance(node.func, ast.Attribute):
                counts[node.func.attr] += 1
    return counts


def _candidates(relative: str, tree: ast.Module, text: str, calls: Counter[str]) -> list[str]:
    """Prompt rows for one module's forwarding wrappers and single-export tiny shape."""
    rows = []
    definitions = [
        node for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]
    public = [node for node in definitions if not node.name.startswith("_")]
    if len(public) == 1 and len(text.splitlines()) <= TINY_MODULE_LINES:
        node = public[0]
        rows.append(f"{relative}:{node.lineno}: tiny module with one public definition {node.name}")
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        call = _forwarding_call(node)
        if call is not None and calls[node.name] <= 1:
            rows.append(
                f"{relative}:{node.lineno}: {node.name} forwards to {ast.unparse(call.func)} with {calls[node.name]} call(s)"
            )
    return rows


def _scan() -> list[str]:
    files: list[tuple[str, ast.Module, str]] = []
    for path in maintained_files():
        relative = display_path(path)
        if path.suffix != ".py" or relative.startswith("scripts/tests/") or not relative.startswith(ROOTS):
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        try:
            files.append((relative, ast.parse(text), text))
        except SyntaxError:
            continue
    calls = _count_calls([tree for _relative, tree, _text in files])
    found = []
    for relative, tree, text in files:
        found.extend(_candidates(relative, tree, text, calls))
    return found


def main() -> int:
    return report_scan(__doc__, _scan)


if __name__ == "__main__":
    raise SystemExit(main())
