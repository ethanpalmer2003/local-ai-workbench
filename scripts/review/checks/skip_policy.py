"""Require every test skip to carry an explicit non-empty reason.

A skip without a reason hides why a test did not run. The gate reads test sources for `skipTest`,
`skipUnless`, `skipIf`, `skip` and raised `SkipTest` calls and requires each reason argument to be a
non-empty string literal. The skipped test's existing case category is reported by the suite summary.
"""

import ast
from pathlib import Path

from scripts.review.checks import source_findings
from scripts.review.core.config import REVIEW
from scripts.review.core.sources import check_targets

SKIP_NAMES = frozenset({"skip", "skipIf", "skipUnless", "skipTest", "skipif"})
MODULE_ROOTS = frozenset({"pytest", "unittest"})


def _root_name(expression: ast.expr) -> str:
    """The leading identifier of a dotted call target."""
    while isinstance(expression, ast.Attribute):
        expression = expression.value
    return expression.id if isinstance(expression, ast.Name) else ""


def _reason_node(node: ast.Call, index: int) -> ast.expr | None:
    """The reason argument of a skip call, positional or by keyword."""
    for keyword in node.keywords:
        if keyword.arg == "reason":
            return keyword.value
    return node.args[index] if len(node.args) > index else None


def _has_reason(expression: ast.expr | None) -> bool:
    """Whether a reason expression contains a non-empty string literal."""
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return bool(expression.value.strip())
    if isinstance(expression, ast.JoinedStr):
        return any(
            isinstance(part, ast.Constant) and isinstance(part.value, str) and bool(part.value.strip())
            for part in expression.values
        )
    return False


def _skip_call(node: ast.Call) -> tuple[str, int] | None:
    """The skip call name and its reason argument index, or None for other calls."""
    function = node.func
    name = (
        function.attr if isinstance(function, ast.Attribute) else function.id if isinstance(function, ast.Name) else ""
    )
    if name not in SKIP_NAMES:
        return None
    if name == "skipTest":
        return name, 0
    if _root_name(function) not in MODULE_ROOTS:
        return None
    return name, 0 if name == "skip" else 1


def _skip_site(node: ast.AST) -> tuple[int, ast.Call, str, int] | None:
    """Skip call or raised SkipTest call, with its line, name and reason argument index."""
    if isinstance(node, ast.Call):
        skip = _skip_call(node)
        if skip is not None:
            return node.lineno, node, skip[0], skip[1]
    elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
        function = node.exc.func
        name = (
            function.attr
            if isinstance(function, ast.Attribute)
            else function.id
            if isinstance(function, ast.Name)
            else ""
        )
        if name == "SkipTest":
            return node.lineno, node.exc, name, 0
    return None


def _source_issues(relative: str, text: str) -> list[tuple[str, int, str]]:
    """Findings for every skip call without an explicit non-empty reason."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    issues: list[tuple[str, int, str]] = []
    for node in ast.walk(tree):
        site = _skip_site(node)
        if site is None:
            continue
        line, call, name, index = site
        if not _has_reason(_reason_node(call, index)):
            issues.append((relative, line, f"{name} needs a non-empty skip reason"))
    return sorted(issues, key=lambda item: item[1])


def _scan(paths: list[Path] | None = None) -> list[tuple[str, int, str]]:
    """Every skip-policy finding across maintained Python files or supplied paths."""
    files = check_targets([], (".py",)) if paths is None else [path for path in paths if path.suffix == ".py"]
    found: list[tuple[str, int, str]] = []
    for path in sorted(files):
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        found.extend(_source_issues(REVIEW.relative(path), text))
    return found


def main(argv: list[str] | None = None) -> int:
    return source_findings.report(argv, __doc__, "call", "Skip policy", "unexplained skip(s)", _scan)


if __name__ == "__main__":
    raise SystemExit(main())
