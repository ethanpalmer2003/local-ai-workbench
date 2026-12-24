"""Reject inline catalog lookups that reinvent the models API helpers.

A comprehension filtering ``models_for(...)`` rows by group or filename is a private copy of a catalog
lookup. The copies drift: one renamed group left three sites returning nothing. Call
``first_by_filename_prefix`` or iterate ``models_for`` plainly instead.
"""

import ast
from pathlib import Path
from typing import NamedTuple

from scripts.review.core.config import REVIEW
from scripts.shared.section_output import collect_findings, make_main

OWNER_PARTS = ("config", "models")
LOOKUP_ATTRS = frozenset({"group", "filename"})


class Finding(NamedTuple):
    """One inline catalog lookup outside the models package."""

    relative: str
    line: int


def _is_models_for_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Name) and func.id == "models_for") or (
        isinstance(func, ast.Attribute) and func.attr == "models_for"
    )


def _filters_on_lookup_attrs(comprehension: ast.comprehension) -> bool:
    return any(
        isinstance(node, ast.Attribute) and node.attr in LOOKUP_ATTRS
        for condition in comprehension.ifs
        for node in ast.walk(condition)
    )


def _findings_for(relative: str, text: str) -> list[Finding]:
    """Inline models_for comprehensions filtering on group or filename in one module."""
    try:
        tree = ast.parse(text, filename=relative)
    except SyntaxError:
        return []
    found: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
            first = node.generators[0] if node.generators else None
            if first is not None and _is_models_for_call(first.iter) and _filters_on_lookup_attrs(first):
                found.append(Finding(relative, node.lineno))
    return found


def _describe(path: Path, text: str) -> list[str]:
    relative = REVIEW.relative(REVIEW.source_root / path)
    return [
        f"{finding.relative}:{finding.line}: inline models_for lookup duplicates catalog helpers"
        for finding in _findings_for(relative, text)
    ]


def _scan() -> list[str]:
    return collect_findings(
        REVIEW.python_sources([REVIEW.source_root]),
        _describe,
        skip=lambda path: path.parts[:2] == OWNER_PARTS or "review" in path.parts,
    )


main = make_main("Model lookups", "use the catalog helper instead", _scan)


if __name__ == "__main__":
    raise SystemExit(main())
