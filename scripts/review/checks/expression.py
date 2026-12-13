"""A condition nests operators to three levels: its root, at most two inside it.

`a or (b and (c or (d and e)))` reads as one sentence with a hinge a reader has to hold in working
memory, and the fix is the same every time: extract `blocked = b and c` and the condition becomes a
short list of named facts. A chain inside one operator node (`a or b or c`) stays allowed, because it
is read in one pass. What the check counts is how deep operator nodes nest. A call or comprehension is
one fact whatever it contains, so its inside is not counted.

The same check also refuses a physical line carrying more than thirty AST nodes once f-string
interpolations are excluded. Table-row f-strings are formatting, not logic, and counting their
interpolated expressions is what got this measure rejected when it was first counted.
"""

import ast
from collections import Counter

from scripts.config import project_config as project_cfg
from scripts.review.registries.sources import check_targets
from scripts.review.reuse import MAX_REPORTED
from scripts.shared.tables import render_table

# the first nesting depth the rule refuses: root plus two inside it is the allowance
MAX_DEPTH = 3
# AST nodes on one physical line outside f-string interpolations: past this the line is doing
# several things at once and named parts read better than the count
MAX_LINE_NODES = 30
CONDITIONS = ast.If | ast.While | ast.IfExp
# a call or comprehension is one fact whatever it does inside. The rule is about the condition's own hooks
OPAQUE = ast.Call | ast.Lambda | ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp


def nesting(node: ast.expr, depth: int = 0) -> int:
    """How deeply boolean, comparison and negation operators nest inside one condition."""
    deepest = depth
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, ast.expr) or isinstance(child, OPAQUE):
            continue
        inner = depth + 1 if isinstance(child, (ast.BoolOp, ast.Compare, ast.UnaryOp)) else depth
        deepest = max(deepest, nesting(child, inner))
    return deepest


def _relative(path) -> str:
    """The path as written in findings, relative when the file sits in the tree."""
    try:
        return path.relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return path.as_posix()


def overlong_conditions(path) -> list[tuple[str, int, int, str]]:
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
        depth = nesting(node.test)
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


def dense_lines(path) -> list[tuple[str, int, int]]:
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
    findings = [item for path in targets for item in overlong_conditions(path)]
    dense = [item for path in targets for item in dense_lines(path)]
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
        print(f"[TRUNCATED] {len(findings) - MAX_REPORTED} more finding(s)")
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
        print(f"[TRUNCATED] {len(dense) - MAX_REPORTED} more dense line(s)")
    if findings or dense:
        print(
            f"[FAIL] {len(findings)} condition(s) nest {MAX_DEPTH} or more operator layers, "
            f"{len(dense)} line(s) over {MAX_LINE_NODES} AST nodes; name the parts"
        )
        return 1
    print(
        f"[OK] Expression depth: {len(targets)} files, every condition nests fewer than {MAX_DEPTH}, "
        f"every line within {MAX_LINE_NODES} nodes"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
