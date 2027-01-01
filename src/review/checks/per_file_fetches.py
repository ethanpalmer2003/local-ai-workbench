"""Source trees and multi-file sets come from one clone or archive, never a request per file."""

import ast
import re
from pathlib import Path

from src.review.core import sources
from src.review.core.reuse import MAX_REPORTED
from src.shared import section_output
from src.shared.io import paths

CONTENTS_PATH = re.compile(r"/contents(?:/|\?|$)")
HTTP_ROOTS = frozenset({"requests", "httpx"})
WRITE_METHODS = (".write_bytes", ".write_text")


def _is_http(node: ast.Call) -> bool:
    name = ast.unparse(node.func)
    if name == "urlopen" or name.endswith(".urlopen"):
        return True
    return name.split(".", 1)[0] in HTTP_ROOTS


def _writes_file(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            name = ast.unparse(sub.func)
            if name.endswith(WRITE_METHODS) or name in {"open", "io.open"}:
                return True
    return False


def _recursive(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == fn.name
        for node in ast.walk(fn)
    )


def _structure_issue(node: ast.AST, path: Path) -> str | None:
    line = getattr(node, "lineno", 1)
    if isinstance(node, (ast.For, ast.While, ast.comprehension)):
        calls = [sub for sub in ast.walk(node) if isinstance(sub, ast.Call) and _is_http(sub)]
        if calls and _writes_file(node):
            return f"{paths.display_path(path)}:{line}: per-file download loop"
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        has_http = any(isinstance(sub, ast.Call) and _is_http(sub) for sub in ast.walk(node))
        if has_http and _recursive(node):
            return f"{paths.display_path(path)}:{node.lineno}: recursive HTTP fetch"
    return None


def _issues(path: Path) -> list[str]:
    """Contents API strings, recursive HTTP fetchers and loops fetching and writing files."""
    if path.resolve() == Path(__file__).resolve():
        return []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value
            if CONTENTS_PATH.search(value) or value == "download_url":
                found.append(f"{paths.display_path(path)}:{node.lineno}: GitHub contents API per-file fetch")
        if found_cause := _structure_issue(node, path):
            found.append(found_cause)

    def order(issue: str) -> int:
        return int(issue.rsplit(":", 2)[-2])

    return sorted(set(found), key=order)


def main(argv: list[str] | None = None) -> int:
    files = [path for path in sources.check_targets(argv, (".py",)) if "tests" not in path.parts]
    found: list[str] = []
    for path in files:
        found.extend(_issues(path))
    if found:
        section_output.emit_capped(found, MAX_REPORTED)
        print(f"[FAIL] Per-file fetches: {len(found)} issue(s); use one clone or archive")
        return 1
    print(f"[OK] Per-file fetches: {len(files)} files, 0 issues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
