"""Reject a second way to do one job: structural copies and parallel write entry points.

Two deterministic rules run over maintained production Python. A function whose AST matches another
after names, constants, annotations and docstrings are normalized is one implementation under two
names. Public functions in one module that share a verb and write through the same private
persistence helper are two entry points for one store. Semantic duplicates that differ in structure
still need the review question and the opt-in embedding check.
"""

import argparse
import ast
import copy
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from scripts.review.core.sources import top_level_functions
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings

MIN_LINES = 3
MIN_NODES = 20
PERSISTENCE_PREFIXES = ("_write", "_save", "_store", "_persist")


@dataclass(frozen=True)
class _Site:
    """One function definition and its location in the tree."""

    relative: str
    name: str
    line: int
    nodes: int


class _Normalize(ast.NodeTransformer):
    """Replace names, argument labels, constants and docstrings with placeholders."""

    def visit_Name(self, node: ast.Name) -> ast.AST:
        return ast.copy_location(ast.Name(id="N", ctx=node.ctx), node)

    def visit_arg(self, node: ast.arg) -> ast.AST:
        return ast.copy_location(ast.arg(arg="A", annotation=None), node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        return ast.copy_location(ast.Constant(value=type(node.value).__name__), node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        return self._function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AST:
        return self._function(node)

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> ast.AST:
        copied = copy.deepcopy(node)
        if (
            copied.body
            and isinstance(copied.body[0], ast.Expr)
            and isinstance(copied.body[0].value, ast.Constant)
            and isinstance(copied.body[0].value.value, str)
        ):
            copied.body = copied.body[1:]
        copied.name = "F"
        copied.decorator_list = []
        copied.returns = None
        copied.type_comment = None
        copied.type_params = []
        return self.generic_visit(copied)


SUBSTANTIVE = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith, ast.Match)


def _substantive(normalized: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the body holds real logic rather than one delegating return."""
    body = normalized.body
    if len(body) >= 2:
        return True
    return bool(body) and isinstance(body[0], SUBSTANTIVE)


def _shape(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, int] | None:
    """Normalized AST dump and node count for one function, or None below the size floor."""
    if node.end_lineno is None or node.end_lineno - node.lineno + 1 < MIN_LINES:
        return None
    normalized = _Normalize().visit(node)
    if not _substantive(normalized):
        return None
    nodes = sum(1 for _ in ast.walk(normalized))
    if nodes < MIN_NODES:
        return None
    return ast.dump(normalized, include_attributes=False), nodes


def _called_persistence_helpers(node: ast.AST, helpers: set[str]) -> set[str]:
    """Private persistence helpers in this module that one function calls."""
    found: set[str] = set()
    for item in ast.walk(node):
        if not isinstance(item, ast.Call):
            continue
        function = item.func
        name = (
            function.id
            if isinstance(function, ast.Name)
            else function.attr
            if isinstance(function, ast.Attribute)
            else ""
        )
        if name in helpers:
            found.add(name)
    return found


def _entry_point_findings(relative: str, tree: ast.Module) -> list[str]:
    """Public functions in one module that share a verb and call the same private writer helper."""
    helpers = {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("_")
        and node.name.startswith(PERSISTENCE_PREFIXES)
    }
    if not helpers:
        return []
    groups: dict[tuple[str, str], list[tuple[str, int]]] = defaultdict(list)
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or node.name.startswith("_"):
            continue
        verb = node.name.split("_", 1)[0]
        for helper in _called_persistence_helpers(node, helpers):
            groups[(helper, verb)].append((node.name, node.lineno))
    findings = []
    for (helper, verb), sites in sorted(groups.items()):
        if len(sites) < 2:
            continue
        ordered = sorted(sites, key=lambda site: (site[1], site[0]))
        names = ", ".join(f"{name}:{line}" for name, line in ordered)
        findings.append(
            f"{relative}:{ordered[0][1]}: {helper} is called by {len(sites)} {verb}_* entry points "
            f"({names}); keep one writer"
        )
    return findings


def _scan(paths: list[Path] | None = None) -> list[str]:
    """Every structural copy and parallel write entry point in the supplied or maintained Python."""
    files = [path for path in maintained_files() if path.suffix == ".py"] if paths is None else paths
    shapes: dict[str, list[_Site]] = defaultdict(list)
    found: list[str] = []
    for path in files:
        relative = display_path(path)
        if relative.startswith("scripts/tests/"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig", errors="replace"))
        except (OSError, SyntaxError):
            continue
        found.extend(_entry_point_findings(relative, tree))
        for node in top_level_functions(tree):
            if node.name == "main" or node.name.startswith("__"):
                continue
            shaped = _shape(node)
            if shaped is None:
                continue
            shape, nodes = shaped
            shapes[shape].append(_Site(relative, node.name, node.lineno, nodes))
    for group in shapes.values():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda s: (s.relative, s.line))
        sites = ", ".join(f"{site.relative}:{site.line} {site.name}" for site in ordered)
        first = ordered[0]
        found.append(
            f"{first.relative}:{first.line}: {len(group)} functions share one AST shape ({sites}); keep one owner"
        )
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    """Fail when one job has a structural copy or a parallel write entry point."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    problems = _scan()
    emit_findings(problems)
    if problems:
        print(f"[FAIL] One way: {len(problems)} finding(s)")
        return 1
    print("[OK] One way: 0 findings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
