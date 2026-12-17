"""Reject tests that pin a concrete config path, tool id or build folder instead of a general rule.

A test that compares production configuration against a literal path, tool id, build folder or version
locks one configured case in place. Prefer a broad check over the configured set or the filesystem. This
gate fails on each matching assertion and names its test.
"""

import argparse
import ast
from collections.abc import Callable
from typing import NamedTuple

from scripts.review.core.config import REVIEW
from scripts.shared.section_output import emit_findings

CONFIG_MODULE_PREFIX = "scripts.config."
CONFIG_MODULES = frozenset(
    {
        "scripts.download.frameworks.framework_catalog",
        "scripts.download.frameworks.update_shared",
        "scripts.download.frameworks.llamacpp.updates",
    }
)
PATH_CALLS = frozenset({"framework_install_dir", "component"})
IDENTITY_FIELDS = frozenset({"framework", "BUILDS", "COMPONENTS"})
IDENTITY_SUFFIXES = ("_DIR", "_PATH", "_EXE")


class Finding(NamedTuple):
    """One test assertion pinning a concrete path or identity literal."""

    relative: str
    line: int
    test: str
    expression: str


def _is_config_module(module: str) -> bool:
    return module.startswith(CONFIG_MODULE_PREFIX) or module in CONFIG_MODULES


def _config_aliases(tree: ast.Module) -> dict[str, str]:
    """Local names bound to production configuration modules in one test module."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                full = f"{module}.{alias.name}" if module else alias.name
                if _is_config_module(full):
                    aliases[alias.asname or alias.name] = full
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if _is_config_module(alias.name):
                    aliases[alias.asname or alias.name.split(".")[0]] = alias.name
    return aliases


def _alias_attrs(expr: ast.AST) -> tuple[str | None, list[str]]:
    attrs: list[str] = []
    current = expr
    while isinstance(current, ast.Attribute):
        attrs.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        return current.id, list(reversed(attrs))
    return None, []


def _has_identity_marker(attrs: list[str]) -> bool:
    return any(attr in IDENTITY_FIELDS or attr.endswith(IDENTITY_SUFFIXES) or "BUILD" in attr.upper() for attr in attrs)


def _is_config_path(expr: ast.AST, aliases: dict[str, str]) -> bool:
    """Whether an expression reads a configured path, build folder or framework identity."""
    if isinstance(expr, ast.Name):
        return False
    if isinstance(expr, ast.Call):
        return (
            isinstance(expr.func, ast.Attribute)
            and isinstance(expr.func.value, ast.Name)
            and expr.func.value.id in aliases
            and expr.func.attr in PATH_CALLS
        )
    if isinstance(expr, ast.Attribute):
        if _is_config_path(expr.value, aliases):
            return True
        root, attrs = _alias_attrs(expr)
        return root in aliases and _has_identity_marker(attrs)
    if isinstance(expr, ast.Subscript):
        return _is_config_path(expr.value, aliases)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        return _is_config_path(expr.left, aliases) or _is_config_path(expr.right, aliases)
    return False


def _literalish(expr: ast.AST) -> bool:
    if isinstance(expr, ast.Constant):
        return isinstance(expr.value, str) and expr.value != ""
    return (
        isinstance(expr, ast.BinOp)
        and isinstance(expr.op, ast.Div)
        and (_literalish(expr.left) or _literalish(expr.right))
    )


def _contains_literal(expr: ast.AST) -> bool:
    return any(isinstance(node, ast.Constant) and isinstance(node.value, str) for node in ast.walk(expr))


def _assertion_pins(node: ast.AST, aliases: dict[str, str]) -> bool:
    """Whether one assertion compares configured path data with a literal."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or len(node.args) < 2:
        return False
    attr = node.func.attr
    if attr in {"assertEqual", "assertNotEqual"}:
        left, right = node.args[0], node.args[1]
        if (_literalish(right) and _is_config_path(left, aliases)) or (
            _literalish(left) and _is_config_path(right, aliases)
        ):
            return True
        return (
            _is_config_path(left, aliases)
            and _is_config_path(right, aliases)
            and (_contains_literal(left) or _contains_literal(right))
        )
    if attr in {"assertIn", "assertNotIn"}:
        member, container = node.args[0], node.args[1]
        return _literalish(member) and _is_config_path(container, aliases)
    return False


def _method_findings(
    relative: str, method: ast.FunctionDef | ast.AsyncFunctionDef, aliases: dict[str, str]
) -> list[Finding]:
    if not method.name.startswith("test_"):
        return []
    found: list[Finding] = []
    for node in ast.walk(method):
        if isinstance(node, ast.Call) and _assertion_pins(node, aliases):
            found.append(Finding(relative, node.lineno, method.name, ast.unparse(node)))
    return found


def _findings_for(relative: str, text: str) -> list[Finding]:
    """Literal config/path pins inside one test module."""
    try:
        tree = ast.parse(text, filename=relative)
    except SyntaxError:
        return []
    aliases = _config_aliases(tree)
    found: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.extend(_method_findings(relative, node, aliases))
    return found


def _scan() -> list[str]:
    found: list[str] = []
    for path in sorted(REVIEW.test_cases_root.rglob("*.py")):
        if "__pycache__" in path.parts or path.name == "__init__.py":
            continue
        relative = path.relative_to(REVIEW.root).as_posix()
        for finding in _findings_for(relative, path.read_text(encoding="utf-8-sig")):
            found.append(f"{finding.relative}:{finding.line}: {finding.test} pins {finding.expression}")
    return found


def main(argv: list[str] | None = None, *, scan: Callable[[], list[str]] | None = None) -> int:
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    found = _scan() if scan is None else scan()
    emit_findings(found)
    if found:
        print(f"[FAIL] Specific regressions: {len(found)} finding(s); replace each literal pin with a general rule")
        return 1
    print("[OK] Specific regressions: 0 findings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
