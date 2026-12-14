"""Console output is one line or a table: a print may not emit two content lines.

`print("a\\nb")` makes the number of console lines a property of prose rather than data, and the
reader cannot tell how long a run will be. Reports belong in `scripts/shared/tables.render_table`,
which builds every row from the data. A leading blank line before a heading stays allowed, because it
is a separator rather than a second line of output.

`--census` counts every print by the number of content lines it can emit, which is how a decision to
widen or narrow the rule starts.

`--lists` classifies printed lists: a newline-joined dump or a loop whose body only prints and
accumulates lines is a listing, and a listing is either a table (`render_table`, or at least two
width-padded fields so the columns line up) or grouped (built with `groupby`/`defaultdict`, nested
loops, or a join over `.items()`). A print beside real work in a loop is progress, not a listing, and
stays exempt. Listings that are neither fail the check: a print is one line, or it renders through a
table, grouped by category where the list has categories.

Progress is a bar, not a print per item. A print inside a finite work loop that references only the
loop target, its index, the iterable, or the enclosing parameters announces progress and fails the
check: wrap the loop in `scripts.shared.progress.progress` instead. A print interpolating a value
the loop body computed is a result and stays a print, as does a passthrough of a producer call's
lines (a log tail streams in its own order). While loops are unbounded waits, not progress over a
total, and stay exempt.

Authored lines carry a bracket tag. A print whose literal text does not start with `[` (dynamic
`[{tag}]` included) fails the check, so log lines stay greppable by tag. Table renders, heading
separators (`===`, `---`), blank separators, single-interpolation passthroughs, and variable or
JSON output stay exempt: a tag there would corrupt the table, the stream, or the machine-readable
line.

Output is data, not prose. A sentence-like literal in a print (eight or more words and no data
structure, the line-length check's own definition) is reported as prose: verdicts belong in tables
or short tagged lines, and the one place full sentences stay is an instruction to whoever must act
next, tagged `[NEXT]`. Prose findings are report-only until the census reaches zero, then they fail
like every other shape here.
"""

import argparse
import ast
from collections import Counter
from pathlib import Path

from scripts.review.checks.line_length import sentence_like
from scripts.review.registries.sources import check_targets
from scripts.review.reuse import MAX_REPORTED
from scripts.shared.paths import display_path
from scripts.shared.section_output import emit_findings
from scripts.shared.tables import render_table


def _literal_lines(values: list[str]) -> int:
    """Content lines the joined literals emit. A leading or trailing blank line is a separator."""
    text = "".join(values)
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return len(lines)


def _print_strings(node: ast.Call) -> list[str]:
    """Every literal string a print call contributes, from plain strings and f-strings alike."""
    found: list[str] = []
    for argument in node.args:
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
            found.append(argument.value)
        elif isinstance(argument, ast.JoinedStr):
            found.extend(
                value.value
                for value in argument.values
                if isinstance(value, ast.Constant) and isinstance(value.value, str)
            )
    return found


def _sites(tree: ast.Module) -> list[tuple[ast.Call, int]]:
    """Every print call with the number of content lines its literals can emit."""
    sites: list[tuple[ast.Call, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            sites.append((node, _literal_lines(_print_strings(node))))
    return sites


def _tree(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, SyntaxError):
        return None


def issues(path: Path) -> list[str]:
    """Every print in one file that would emit more than one line of content."""
    tree = _tree(path)
    if tree is None:
        return []
    return [
        f"{display_path(path)}:{node.lineno}: print emits {lines} lines; use render_table"
        for node, lines in _sites(tree)
        if lines > 1
    ]


TABLE_CALLS = ("render_table", "render_fields", "render_grouped_table")
GROUP_CALLS = ("groupby", "defaultdict")


def _call_name(node: ast.Call) -> str:
    """The plain or attribute name a call invokes, or empty for anything computed."""
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else ""


def _newline_join(node: ast.AST) -> bool:
    """A `"\n".join(...)` call: its line count is the collection's size, not one line."""
    return (
        isinstance(node, ast.Call)
        and _call_name(node) == "join"
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Constant)
        and isinstance(node.func.value.value, str)
        and "\n" in node.func.value.value
    )


def _has_width(spec: str) -> bool:
    """Whether a format spec carries a width: optional fill/alignment first, then digits. `.3f` has none."""
    start = 2 if len(spec) > 1 and spec[1] in "<>^" else 1 if spec[:1] in ("<", ">", "^") else 0
    return start < len(spec) and spec[start].isdigit()


def _padded_fields(node: ast.AST) -> int:
    """Width-padded f-string fields in a subtree: two or more means the columns line up by hand."""
    found = 0
    for sub in ast.walk(node):
        if isinstance(sub, ast.JoinedStr):
            for value in sub.values:
                if isinstance(value, ast.FormattedValue) and value.format_spec is not None:
                    spec = "".join(
                        item.value
                        for item in ast.walk(value.format_spec)
                        if isinstance(item, ast.Constant) and isinstance(item.value, str)
                    )
                    if _has_width(spec):
                        found += 1
    return found


def _function_names(func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[set[str], set[str], bool]:
    """Names holding table text or newline-joined text in one function, and whether it groups."""
    table_names: set[str] = set()
    joined_names: set[str] = set()
    grouped = False
    for sub in ast.walk(func):
        if isinstance(sub, ast.Assign):
            targets = [target.id for target in sub.targets if isinstance(target, ast.Name)]
            if isinstance(sub.value, ast.Call) and _call_name(sub.value) in TABLE_CALLS:
                table_names.update(targets)
            if _newline_join(sub.value):
                joined_names.update(targets)
        if isinstance(sub, ast.Call) and _call_name(sub) in GROUP_CALLS:
            grouped = True
        if isinstance(sub, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
            grouped = grouped or any(
                isinstance(gen.iter, ast.Call) and _call_name(gen.iter) == "items" for gen in sub.generators
            )
    return table_names, joined_names, grouped


def _is_table(node: ast.Call, table_names: set[str]) -> bool:
    """A print that renders a table: the shared renderer, a variable holding one, or padded fields."""
    if _call_name(node) == "print" and any(
        (isinstance(arg, ast.Call) and _call_name(arg) in TABLE_CALLS)
        or (isinstance(arg, ast.Name) and arg.id in table_names)
        for arg in node.args
    ):
        return True
    return _padded_fields(node) >= 2


def _listing_loop(node: ast.For | ast.AsyncFor) -> bool:
    """A loop whose body only prints and accumulates: a listing, not progress beside real work.

    A loop over a call streams its producer's lines live (a subprocess tail, visible output), so
    delaying them into a table would hide the stream. That shape stays exempt.
    """
    if not node.body or (isinstance(node.iter, ast.Call) and _call_name(node.iter) not in FINITE_CALLS):
        return False
    for statement in node.body:
        if isinstance(statement, ast.Assign):
            # an assignment that calls real work is progress beside that work, not a listing
            if any(
                isinstance(part, ast.Call) and _call_name(part) not in ("append", "extend")
                for part in ast.walk(statement)
            ):
                return False
            continue
        if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)):
            return False
        # nested calls count too: append(measure(...)) is work progressing, not a line accumulating
        names = {_call_name(part) for part in ast.walk(statement) if isinstance(part, ast.Call)}
        if not names <= {"print", "append", "extend"}:
            return False
    return any(
        isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and _call_name(stmt.value) == "print"
        for stmt in node.body
    )


def _loop_kind(node: ast.For | ast.AsyncFor, depth: int, table_names: set[str], grouped: bool) -> str:
    """Table if any body print lines its columns up, else grouped when nested or grouped, else plain."""
    prints = [
        stmt.value
        for stmt in node.body
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and _call_name(stmt.value) == "print"
    ]
    if any(_is_table(call, table_names) for call in prints):
        return "table"
    return "grouped" if grouped or depth else "plain"


def _is_tail(node: ast.AST) -> bool:
    """A newline join over `splitlines()`: a log tail keeping the producer's own line order."""
    if not (isinstance(node, ast.Call) and _call_name(node) == "join" and node.args):
        return False
    source = node.args[0]
    while isinstance(source, ast.Subscript):
        source = source.value
    return isinstance(source, ast.Call) and _call_name(source) == "splitlines"


def _dump_kind(node: ast.Call, joined_names: set[str], table_names: set[str], grouped: bool) -> str | None:
    """The kind of a newline-join dump print, or None when the print dumps nothing unbounded.

    A join over `splitlines()` is a log tail: passthrough lines in their own order, not a listing.
    """
    dumped = any(
        (_newline_join(arg) and not _is_tail(arg)) or (isinstance(arg, ast.Name) and arg.id in joined_names)
        for arg in node.args
    )
    if not dumped or _is_table(node, table_names):
        return None
    return "grouped" if grouped else "plain"


def _visit_listing(
    node: ast.AST,
    depth: int,
    table_names: set[str],
    joined_names: set[str],
    grouped: bool,
    sites: list[tuple[int, str]],
) -> None:
    """Walk one subtree recording listing sites. Function scope resets the name sets it owns."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        names = _function_names(node)
        for statement in node.body:
            _visit_listing(statement, depth, *names, sites)
        return
    if isinstance(node, (ast.For, ast.AsyncFor)) and _listing_loop(node):
        sites.append((node.lineno, _loop_kind(node, depth, table_names, grouped)))
        return
    if isinstance(node, ast.Call) and _call_name(node) == "print":
        kind = _dump_kind(node, joined_names, table_names, grouped)
        if kind is not None:
            sites.append((node.lineno, kind))
        return
    for child in ast.iter_child_nodes(node):
        _visit_listing(
            child,
            depth + (1 if isinstance(node, (ast.For, ast.AsyncFor, ast.While)) else 0),
            table_names,
            joined_names,
            grouped,
            sites,
        )


def listing_sites(path: Path) -> list[tuple[int, str]]:
    """Every printed list in one file as (line, kind): table, grouped, or plain (neither)."""
    tree = _tree(path)
    if tree is None:
        return []
    sites: list[tuple[int, str]] = []
    for statement in tree.body:
        _visit_listing(statement, 0, set(), set(), False, sites)
    return sites


def listings(paths: list[Path]) -> Counter[str]:
    """How many printed lists are tables, grouped, or neither."""
    counts: Counter[str] = Counter()
    for path in paths:
        counts.update(kind for _line, kind in listing_sites(path))
    return counts


def plain_listings(paths: list[Path]) -> list[str]:
    """Every printed list that is neither a table nor grouped, for conversion."""
    found = []
    for path in paths:
        for line, kind in listing_sites(path):
            if kind == "plain":
                found.append(f"{display_path(path)}:{line}: printed list is neither a table nor grouped")
    return found


FINITE_CALLS = ("enumerate", "range", "progress", "sorted", "reversed")


def _names_in(node: ast.AST) -> set[str]:
    """Every name a subtree references."""
    return {part.id for part in ast.walk(node) if isinstance(part, ast.Name)}


def _referenced(call: ast.Call) -> set[str]:
    """Names a print call reads, excluding the functions it invokes (`len`, `str`, `print` itself)."""
    called = {part.func.id for part in ast.walk(call) if isinstance(part, ast.Call) and isinstance(part.func, ast.Name)}
    return _names_in(call) - called


def _is_work_loop(node: ast.For | ast.AsyncFor) -> bool:
    """A finite loop over a named collection whose body does work beyond printing and accumulating.

    A loop over a producer call streams its lines live (a subprocess tail, visible output). Only a
    call that wraps a finite collection (`enumerate`, `range`, `progress`, `sorted`) still counts.
    The iterable's own call is not work: `sorted(targets)` sorts once, before the loop starts.
    """
    if isinstance(node.iter, ast.Call) and _call_name(node.iter) not in FINITE_CALLS:
        return False
    calls: set[str] = set()
    for statement in node.body:
        calls.update(_work_calls(statement))
    return bool(calls - {"append", "extend"})


def _work_calls(node: ast.AST) -> set[str]:
    """Call names in a subtree outside print calls: a `len()` inside a print announces nothing."""
    found: set[str] = set()
    stack = [node]
    while stack:
        part = stack.pop()
        if isinstance(part, ast.Call) and _call_name(part) == "print":
            continue
        if isinstance(part, ast.Call):
            found.add(_call_name(part))
        stack.extend(ast.iter_child_nodes(part))
    return found


def _has_work(statement: ast.stmt) -> bool:
    """Whether one loop-body statement calls anything beyond print and list accumulation."""
    return bool(_work_calls(statement) - {"append", "extend"})


def _function_params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Every parameter name a function binds, including *args and **kwargs."""
    params = {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
    if node.args.vararg:
        params.add(node.args.vararg.arg)
    if node.args.kwarg:
        params.add(node.args.kwarg.arg)
    return params


def _visit_progress(node: ast.AST, params: set[str], sites: list[int]) -> None:
    """Record announce prints in one subtree.

    An announce is a direct loop-body print, before the loop's first work statement, referencing
    only the loop target, its index, the iterable, or the enclosing parameters. A print after the
    work, or inside a conditional, reports a result or a condition and stays a print.
    """
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for statement in node.body:
            _visit_progress(statement, params | _function_params(node), sites)
        return
    if isinstance(node, (ast.For, ast.AsyncFor)) and _is_work_loop(node):
        allowed = _names_in(node.target) | _names_in(node.iter) | params
        for statement in node.body:
            if _has_work(statement):
                break
            if (
                isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Call)
                and _call_name(statement.value) == "print"
                and _referenced(statement.value) <= allowed
            ):
                sites.append(statement.value.lineno)
        for statement in (*node.body, *node.orelse):
            _visit_progress(statement, params, sites)
        return
    for child in ast.iter_child_nodes(node):
        _visit_progress(child, params, sites)


def progress_sites(path: Path) -> list[int]:
    """Line numbers of progress announce prints in one file: work-loop prints naming only the loop."""
    tree = _tree(path)
    if tree is None:
        return []
    sites: list[int] = []
    for statement in tree.body:
        _visit_progress(statement, set(), sites)
    return sites


def progress_prints(paths: list[Path]) -> list[str]:
    """Every progress announce print, for conversion to a progress bar."""
    found = []
    for path in paths:
        for line in progress_sites(path):
            found.append(f"{display_path(path)}:{line}: progress print in a work loop; wrap the loop in progress()")
    return found


def _print_is_untagged(call: ast.Call, table_names: set[str]) -> bool:
    """Whether a print is an authored line with no bracket tag.

    Table renders and variable or JSON output are not authored lines. A dynamic `[{tag}]` start, a
    heading separator, a blank separator, and a single-interpolation passthrough are already
    shaped for their job and stay exempt. Interpolation-first lines (`f"{row}: ..."`) are authored
    result lines and count.
    """
    parts = list(ast.walk(call))
    if any(isinstance(part, ast.Call) and _call_name(part) in TABLE_CALLS for part in parts):
        return False
    if any(isinstance(part, ast.Name) and part.id in table_names for part in parts):
        return False
    if not call.args:
        return False
    first = call.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        text = first.value
    elif isinstance(first, ast.JoinedStr):
        if len(first.values) == 1 and isinstance(first.values[0], ast.FormattedValue):
            return False
        if not first.values or not isinstance(first.values[0], ast.Constant):
            return True
        if not isinstance(first.values[0].value, str):
            return True
        text = first.values[0].value
    else:
        return False
    stripped = text.lstrip()
    return bool(stripped) and not stripped.startswith(("[", "===", "---"))


def _visit_untagged(node: ast.AST, table_names: set[str], sites: list[int]) -> None:
    """Record untagged authored prints in one subtree, with per-function table variable names."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        names, _joined, _grouped = _function_names(node)
        for statement in node.body:
            _visit_untagged(statement, names, sites)
        return
    if isinstance(node, ast.Call) and _call_name(node) == "print" and _print_is_untagged(node, table_names):
        sites.append(node.lineno)
        return
    for child in ast.iter_child_nodes(node):
        _visit_untagged(child, table_names, sites)


def untagged_sites(path: Path) -> list[int]:
    """Line numbers of authored prints with no bracket tag in one file."""
    tree = _tree(path)
    if tree is None:
        return []
    sites: list[int] = []
    for statement in tree.body:
        _visit_untagged(statement, set(), sites)
    return sites


def untagged_prints(paths: list[Path]) -> list[str]:
    """Every authored print with no bracket tag, for conversion."""
    found = []
    for path in paths:
        for line in untagged_sites(path):
            found.append(f"{display_path(path)}:{line}: untagged print; start the line with a [TAG]")
    return found


def _literal_text(call: ast.Call) -> str:
    """The constant text a print emits, with interpolations reading as their surrounding words."""
    parts: list[str] = []
    for arg in call.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            parts.append(arg.value)
        elif isinstance(arg, ast.JoinedStr):
            parts.extend(
                value.value for value in arg.values if isinstance(value, ast.Constant) and isinstance(value.value, str)
            )
    return " ".join(parts)


def prose_sites(path: Path) -> list[int]:
    """Line numbers of sentence-like print literals in one file, `[NEXT]` instructions exempt."""
    tree = _tree(path)
    if tree is None:
        return []
    sites: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) == "print":
            text = _literal_text(node)
            if sentence_like(text) and not text.lstrip().startswith("[NEXT]"):
                sites.append(node.lineno)
    return sites


def prose_prints(paths: list[Path]) -> list[str]:
    """Every sentence-like print literal, for shortening into tagged data lines."""
    found = []
    for path in paths:
        for line in prose_sites(path):
            found.append(f"{display_path(path)}:{line}: prose print; say it as tagged data or a [NEXT] instruction")
    return found


def census(paths: list[Path]) -> Counter[int]:
    """How many prints emit each number of content lines."""
    counts: Counter[int] = Counter()
    for path in paths:
        tree = _tree(path)
        if tree is not None:
            counts.update(lines for _node, lines in _sites(tree))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="files to check (default: every maintained Python file)")
    parser.add_argument("--census", action="store_true", help="count prints by content lines instead of checking")
    parser.add_argument(
        "--lists", action="store_true", help="report printed lists that are neither tables nor grouped (report-only)"
    )
    args = parser.parse_args(argv)
    files = check_targets(args.paths, (".py",))
    if args.lists:
        counts = listings(files)
        progress = progress_prints(files)
        untagged = untagged_prints(files)
        prose = prose_prints(files)
        print(
            render_table(
                [[kind, str(counts[kind])] for kind in ("table", "grouped", "plain")]
                + [["progress", str(len(progress))], ["untagged", str(len(untagged))], ["prose", str(len(prose))]],
                ("kind", "count"),
            )
        )
        emit_findings(plain_listings(files)[:MAX_REPORTED])
        emit_findings(progress[:MAX_REPORTED])
        emit_findings(untagged[:MAX_REPORTED])
        emit_findings(prose[:MAX_REPORTED])
        print(f"[OK] Output: {sum(counts.values())} printed list(s) in {len(files)} files (report-only)")
        return 0
    if args.census:
        counts = census(files)
        print(render_table([[str(lines), str(count)] for lines, count in sorted(counts.items())], ("lines", "prints")))
        print(f"[OK] Output: {sum(counts.values())} print call(s) in {len(files)} files")
        return 0
    found = [issue for path in files for issue in issues(path)]
    plain = plain_listings(files)
    progress = progress_prints(files)
    untagged = untagged_prints(files)
    prose = prose_prints(files)
    if not found and not plain and not progress and not untagged and not prose:
        print(f"[OK] Output: {len(files)} files, every print is one line or a table")
        return 0
    emit_findings(found[:MAX_REPORTED])
    emit_findings(plain[:MAX_REPORTED])
    emit_findings(progress[:MAX_REPORTED])
    emit_findings(untagged[:MAX_REPORTED])
    emit_findings(prose[:MAX_REPORTED])
    total = len(found) + len(plain) + len(progress) + len(untagged) + len(prose)
    print(f"[FAIL] Output: {total} violation(s) in {len(files)} files")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
