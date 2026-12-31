"""Report check and audit rules that name one concrete path or module instead of a class.

A rule that special-cases one file teaches the next change to add a second path. The report lists
concrete case literals in branches and case collections across the review checks, audits and test
selector, so a reader can replace each with a derived rule or record why it stays.
"""

import argparse
import ast
from pathlib import Path
from typing import NamedTuple

from scripts.config import project_config as project_cfg
from scripts.review.core.config import REVIEW
from scripts.shared.tables import render_table

MAX_REPORTED = 80
PATH_ROOTS = ("scripts/", "notes/", "bat/", "data/", ".agents/")
COLLECTION_CALLS = frozenset({"frozenset", "set", "tuple"})
SELECTOR = project_cfg.TESTS_DIR / "scoped_selection.py"


class Finding(NamedTuple):
    """One concrete case literal found in a rule or its case table."""

    relative: str
    line: int
    kind: str
    detail: str


def _concrete(value: str) -> bool:
    """Whether a string names one concrete repository path or module rather than a root or package."""
    if value.startswith("scripts."):
        return value.count(".") >= 2 and " " not in value
    for root in PATH_ROOTS:
        if value.startswith(root):
            stripped = value.rstrip("/")
            return "/" in stripped and (len(stripped.split("/")) >= 3 or bool(Path(stripped).suffix))
    return False


def _string_values(node: ast.AST) -> list[str]:
    """String elements of one literal collection, including a frozenset/set/tuple call around it."""
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        return [
            element.value
            for element in node.elts
            if isinstance(element, ast.Constant) and isinstance(element.value, str)
        ]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in COLLECTION_CALLS
        and len(node.args) == 1
    ):
        return _string_values(node.args[0])
    return []


def _branch_findings(relative: str, tree: ast.Module) -> list[Finding]:
    found: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            continue
        for child in ast.walk(node.test):
            if not isinstance(child, ast.Constant) or not isinstance(child.value, str):
                continue
            value = child.value
            key = (node.lineno, value)
            if _concrete(value) and key not in seen:
                seen.add(key)
                found.append(Finding(relative, node.lineno, "branch", value))
    return found


def _collection_findings(relative: str, tree: ast.Module) -> list[Finding]:
    found: list[Finding] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = [target.id for target in node.targets if isinstance(target, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
            value = node.value
        else:
            continue
        if value is None or not names:
            continue
        concrete = sorted({item for item in _string_values(value) if _concrete(item)})
        if concrete:
            detail = f"{', '.join(names)}: {', '.join(concrete[:3])}" + (" ..." if len(concrete) > 3 else "")
            found.append(Finding(relative, node.lineno, f"case list ({len(concrete)})", detail))
    return found


def _findings_for(relative: str, text: str) -> list[Finding]:
    """Both branch and case-table findings for one rule source file."""
    try:
        tree = ast.parse(text, filename=relative)
    except SyntaxError:
        return []
    return [*_branch_findings(relative, tree), *_collection_findings(relative, tree)]


def _sources() -> list[Path]:
    """Rule and selector sources, skipping registries whose tables are reviewed as exceptions."""
    roots = (REVIEW.review_root / "checks", REVIEW.review_root / "audit", REVIEW.review_root / "tools")
    files = [path for root in roots for path in sorted(root.rglob("*.py")) if path.name != "__init__.py"]
    if SELECTOR.is_file():
        files.append(SELECTOR)
    return files


def _scan() -> list[Finding]:
    found: list[Finding] = []
    for path in _sources():
        relative = REVIEW.relative(path)
        found.extend(_findings_for(relative, path.read_text(encoding="utf-8", errors="replace")))
    return found


def main(argv: list[str] | None = None) -> int:
    """Print every one-case rule candidate. It reports. a reader decides and generalizes."""
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    found = _scan()
    if not found:
        print("[OK] Generalization audit: no concrete one-case rule candidates")
        return 0
    rows = [[item.relative, str(item.line), item.kind, item.detail] for item in found[:MAX_REPORTED]]
    print(render_table(rows, ("file", "line", "kind", "detail")))
    if len(found) > MAX_REPORTED:
        print(f"[WARN] {len(found) - MAX_REPORTED} further candidate(s) not shown")
    print(f"[INFO] Generalization audit: {len(found)} candidate(s); generalize each or record why it stays")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
