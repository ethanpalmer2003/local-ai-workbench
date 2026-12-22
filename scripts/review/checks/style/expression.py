"""A condition nests operators to three levels: its root, at most two inside it."""

import ast
from collections import Counter

from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_targets
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import save_findings
from scripts.shared.tables import render_table

MAX_DEPTH = 3
MAX_LINE_NODES = 30
CONDITIONS = ast.If | ast.While | ast.IfExp
OPAQUE = ast.Call | ast.Lambda | ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp


def _nesting(node: ast.expr, depth: int = 0) -> int:
    """How deeply boolean, comparison and negation operators nest inside one condition."""
    deepest = depth
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, ast.expr) or isinstance(child, OPAQUE):
            continue
        inner = depth + 1 if isinstance(child, (ast.BoolOp, ast.Compare, ast.UnaryOp)) else depth
        deepest = max(deepest, _nesting(child, inner))
    return deepest


def _relative(path) -> str:
    """The path as written in findings, relative when the file sits in the tree."""
    return REVIEW.relative(path)


def _overlong_conditions(path) -> list[tuple[str, int, int, str]]:
    """(path, line, depth, source) for every if/while/ternary whose condition nests too deeply."""
    found: list[tuple[str, int, int, str]] = []
    relative = _relative(path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if not isinstance(node, CONDITIONS) or node.test is None:
            continue
        depth = _nesting(node.test)
        if depth >= MAX_DEPTH:
            found.append((relative, getattr(node, "lineno", 0), depth, ast.unparse(node.test)))
    return found


def _line_node_counts(tree: ast.Module) -> Counter[int]:
    """AST nodes per physical line, never descending into an f-string interpolation."""
    counts: Counter[int] = Counter()

    def visit(node: ast.AST, in_fstring: bool = False) -> None:
        now = in_fstring or isinstance(node, ast.JoinedStr)
        lineno = getattr(node, "lineno", None)
        if not now and lineno is not None:
            counts[lineno] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, now)

    visit(tree)
    return counts


def _dense_lines(path) -> list[tuple[str, int, int]]:
    """(path, line, node count) for every line over the node limit outside f-strings."""
    relative = _relative(path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    return [
        (relative, lineno, count) for lineno, count in sorted(_line_node_counts(tree).items()) if count > MAX_LINE_NODES
    ]


def main(paths: list[str] | None = None) -> int:
    """Report every condition above the nesting limit and every line above the node limit."""
    targets = check_targets(paths, (".py",)) if paths else check_targets(None, (".py",))
    findings = [item for path in targets for item in _overlong_conditions(path)]
    dense = [item for path in targets for item in _dense_lines(path)]
    if findings:
        print(
            render_table(
                [
                    [relative, str(line), f"condition nests {depth} operator layer(s): {source}"]
                    for relative, line, depth, source in findings[:MAX_REPORTED]
                ],
                ("file", "line", "finding"),
            )
        )
    if len(findings) > MAX_REPORTED:
        saved = save_findings(
            [
                f"{relative}:{line}: condition nests {depth} operator layer(s): {source}"
                for relative, line, depth, source in findings
            ]
        )
        print(
            f"[WARN] {len(findings) - MAX_REPORTED} more finding(s) not shown; full list of {len(findings)}: "
            f"{display_path(saved)}"
        )
    if dense:
        print(
            render_table(
                [
                    [relative, str(line), f"line carries {count} AST nodes outside f-strings (limit {MAX_LINE_NODES})"]
                    for relative, line, count in dense[:MAX_REPORTED]
                ],
                ("file", "line", "finding"),
            )
        )
    if len(dense) > MAX_REPORTED:
        saved = save_findings(
            [
                f"{relative}:{line}: line carries {count} AST nodes outside f-strings (limit {MAX_LINE_NODES})"
                for relative, line, count in dense
            ]
        )
        print(
            f"[WARN] {len(dense) - MAX_REPORTED} more dense line(s) not shown; full list of {len(dense)}: "
            f"{display_path(saved)}"
        )
    if findings or dense:
        print(f"[FAIL] Expression: conds={len(findings)} dense={len(dense)}")
        return 1
    print(f"[OK] Expression: {len(targets)} files clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
