"""Related facets must live in one object, not in parallel tables keyed by the same subject.

A module whose external file format requires parallel maps declares COHESION_EXEMPT with its reason.
"""

import ast
from collections import defaultdict
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.review.core.sources import check_parser
from scripts.shared.file_sets import maintained_files
from scripts.shared.section_output import emit_findings

MIN_SHARED = 4
MIN_OVERLAP = 0.6
EXEMPT_MARKER = "COHESION_EXEMPT"


def _dict_keys(node: ast.Assign) -> tuple[str, frozenset[str]] | None:
    """The name and string keys of one module-level dict literal, else None."""
    if not isinstance(node.value, ast.Dict) or not node.value.keys:
        return None
    if not node.targets or not isinstance(node.targets[0], ast.Name):
        return None
    keys = frozenset(
        key.value for key in node.value.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)
    )
    return node.targets[0].id, keys


def _table_findings(relative: str, tree: ast.Module) -> list[str]:
    """Parallel subject-keyed tables in one file: same subject, facets split across dicts."""
    tables: dict[str, tuple[frozenset[str], int]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            found = _dict_keys(node)
            if found is not None and len(found[1]) >= MIN_SHARED:
                tables[found[0]] = (found[1], node.lineno)
    findings = []
    names = sorted(tables)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            keys, left_line = tables[left]
            other, right_line = tables[right]
            shared = keys & other
            if len(shared) >= MIN_SHARED and len(shared) >= MIN_OVERLAP * min(len(keys), len(other)):
                findings.append(
                    f"{relative}:{left_line}: {left} and {relative}:{right_line}: {right} "
                    f"key the same {len(shared)} subject(s); hold each subject in one record"
                )
    return findings


def _enum_values(node: ast.ClassDef) -> tuple[str, ...]:
    """The string values of one Enum class, sorted, else empty."""
    bases = {getattr(base, "id", None) or getattr(base, "attr", None) for base in node.bases}
    if "Enum" not in bases:
        return ()
    return tuple(
        sorted(
            statement.value.value
            for statement in node.body
            if isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        )
    )


def _enum_findings(trees: dict[str, ast.Module]) -> list[str]:
    """The same vocabulary defined twice: one concept must have one owner enum."""
    by_values: dict[tuple[str, ...], list[tuple[str, int, str]]] = defaultdict(list)
    for relative, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                values = _enum_values(node)
                if len(values) >= 2:
                    by_values[values].append((relative, node.lineno, node.name))
    findings = []
    for values, sites in sorted(by_values.items()):
        if len(sites) < 2:
            continue
        ordered = sorted(sites)
        definitions = ", ".join(f"{relative}:{line} {name}" for relative, line, name in ordered)
        first_relative, first_line, _name = ordered[0]
        findings.append(
            f"{first_relative}:{first_line}: duplicate vocabulary {list(values)} defined by {definitions}; "
            "keep one owner"
        )
    return findings


def _is_exemption_declaration(node: ast.stmt) -> bool:
    if not isinstance(node, ast.Assign):
        return False
    if not any(isinstance(target, ast.Name) and target.id == EXEMPT_MARKER for target in node.targets):
        return False
    value = node.value
    return isinstance(value, ast.Constant) and isinstance(value.value, str) and bool(value.value.strip())


def _declares_exemption(tree: ast.Module) -> bool:
    return any(_is_exemption_declaration(node) for node in tree.body)


def _findings(paths: list[Path] | None = None) -> list[str]:
    """Every split-object finding over the maintained Python sources."""
    files = [path for path in maintained_files() if path.suffix == ".py"] if paths is None else paths
    trees: dict[str, ast.Module] = {}
    found: list[str] = []
    for path in files:
        try:
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        except ValueError:
            relative = path.as_posix()
        if relative.startswith("scripts/tests/"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        if _declares_exemption(tree):
            continue
        trees[relative] = tree
        found.extend(_table_findings(relative, tree))
    found.extend(_enum_findings(trees))
    return sorted(found)


def main(argv: list[str] | None = None) -> int:
    """Fail when related facets are split across parallel tables or duplicate vocabularies."""
    args = check_parser(__doc__, "Python files to check (default: every maintained module)").parse_args(argv)
    selected = (
        [project_cfg.BASE_DIR / value for value in args.paths if Path(value).suffix == ".py"] if args.paths else None
    )
    problems = _findings(selected)
    emit_findings(problems)
    if problems:
        print(f"[FAIL] {len(problems)} split-object finding(s)")
        print("[NEXT] hold each subject in one record, and keep one owner per vocabulary")
        return 1
    print("[OK] every subject lives in one record; every vocabulary has one owner")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
