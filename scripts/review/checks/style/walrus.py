"""One assignment per statement: a walrus inside a comprehension hides where the value comes from.

`[item for item in items if (found := look(item))]` reads as a filter and also binds `found` on every
pass, so a reader has to unroll the comprehension to see what is stored and when. A `while chunk :=
read()` header stays allowed: there the assignment is the whole point of the line.

`--census` counts the shapes the rule still permits, which is how a decision to widen it starts.
"""

import ast
from pathlib import Path

from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_parser, check_targets, count_sites
from scripts.shared.import_graph import ast_parse_text_or_file
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_findings
from scripts.shared.tables import render_table

COMPREHENSIONS = ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
BANNED = "inside a comprehension"


def _context(node: ast.NamedExpr, parents: dict[ast.AST, ast.AST]) -> str:
    """Where a walrus sits, named by the first statement that contains it."""
    current: ast.AST = node
    while current in parents:
        current = parents[current]
        if isinstance(current, COMPREHENSIONS):
            return BANNED
        if isinstance(current, ast.While):
            return "while header"
        if isinstance(current, ast.If):
            return "if header"
    return "inside a statement"


def _sites(tree: ast.Module) -> list[tuple[ast.NamedExpr, str]]:
    """Every walrus in one tree, each with the shape of the statement around it."""
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    return [(node, _context(node, parents)) for node in ast.walk(tree) if isinstance(node, ast.NamedExpr)]


def _issues(path: Path) -> list[str]:
    """Every walrus bound inside a comprehension in one file, with the name it binds."""
    tree = ast_parse_text_or_file(path)
    if tree is None:
        return []
    return [
        f"{display_path(path)}:{node.lineno}: walrus {BANNED} ({node.target.id})"
        for node, kind in _sites(tree)
        if kind == BANNED and isinstance(node.target, ast.Name)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = check_parser(__doc__)
    parser.add_argument("--census", action="store_true", help="count walruses by shape instead of checking")
    args = parser.parse_args(argv)
    files = check_targets(args.paths, (".py",))
    if args.census:
        counts = count_sites(files, lambda tree: (kind for _node, kind in _sites(tree)))
        print(
            render_table(
                [[kind, str(count)] for kind, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))],
                ("kind", "count"),
            )
        )
        print(f"[OK] Walrus: {sum(counts.values())} in {len(counts)} shapes")
        return 0
    found = [issue for path in files for issue in _issues(path)]
    if not found:
        print(f"[OK] Walrus: {len(files)} files, 0 assign-and-test inside a comprehension")
        return 0
    emit_findings(found[:MAX_REPORTED])
    print(f"[FAIL] Walrus: {len(found)} in {len(files)} files")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
