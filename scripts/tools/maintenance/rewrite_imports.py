"""Move Python module paths: the one owner of import syntax and dotted module names.

Run from the repository root, for example:
  python -m scripts.tools.maintenance.rewrite_imports --root scripts --move old.module=new.module

Only explicit module mappings are changed. `rewrite_source` parses one source before rewriting, so
`from package import module` moves to the package the module now lives in, and `rewrite_dotted`
repoints a dotted name wherever it appears whole. `rename_path` calls both for a moved file, and the
CLI applies mappings across a tree without moving anything.
"""

import argparse
import ast
import re
import sys
from collections import defaultdict
from pathlib import Path

EXCLUDED = {".git", ".venv", "__pycache__", "node_modules", "output", "state"}


def _parse_moves(values: list[str]) -> dict[str, str]:
    moves = {}
    for value in values:
        old, separator, new = value.partition("=")
        if not separator or not old or not new:
            raise ValueError(f"Expected OLD.MODULE=NEW.MODULE, got {value!r}")
        if any(not part.isidentifier() for part in (*old.split("."), *new.split("."))):
            raise ValueError(f"Module paths must be dotted identifiers: {value!r}")
        if old in moves and moves[old] != new:
            raise ValueError(f"Conflicting mappings for {old!r}")
        moves[old] = new
    if not moves:
        raise ValueError("Provide at least one --move OLD.MODULE=NEW.MODULE")
    return moves


def _remap(module: str, moves: dict[str, str]) -> str:
    for old in sorted(moves, key=len, reverse=True):
        if module == old or module.startswith(old + "."):
            return moves[old] + module[len(old) :]
    return module


def _alias_text(alias: ast.alias) -> str:
    return alias.name + (f" as {alias.asname}" if alias.asname else "")


def _from_statement(module: str, aliases: list[ast.alias]) -> str:
    return f"from {module} import {', '.join(_alias_text(alias) for alias in aliases)}"


def _rewrite_import(node: ast.Import | ast.ImportFrom, moves: dict[str, str]) -> str | None:
    if isinstance(node, ast.Import):
        if all(_remap(alias.name, moves) == alias.name for alias in node.names):
            return None
        aliases = []
        for alias in node.names:
            name = _remap(alias.name, moves)
            aliases.append(name + (f" as {alias.asname}" if alias.asname else ""))
        return "import " + ", ".join(aliases)

    if node.level or not node.module:
        return None

    mapped_module = _remap(node.module, moves)
    if mapped_module != node.module:
        return _from_statement(mapped_module, node.names)

    groups: dict[str, list[ast.alias]] = defaultdict(list)
    changed = False
    for alias in node.names:
        if alias.name == "*":
            groups[node.module].append(alias)
            continue
        full_name = f"{node.module}.{alias.name}"
        mapped_name = _remap(full_name, moves)
        if mapped_name == full_name:
            groups[node.module].append(alias)
        else:
            parent, leaf = mapped_name.rsplit(".", 1)
            groups[parent].append(ast.alias(name=leaf, asname=alias.asname))
            changed = True

    if not changed:
        return None
    return "\n".join(_from_statement(module, aliases) for module, aliases in groups.items())


def _import_edits(source: str, tree: ast.Module, path: Path, moves: dict[str, str]) -> list[tuple[int, int, list[str]]]:
    """the node's own text stops before a trailing comment, so the raw lines are what is checked."""
    lines = source.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in source else "\n"
    edits = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        old_text = ast.get_source_segment(source, node)
        if not old_text:
            continue
        new_text = _rewrite_import(node, moves)
        if new_text is None:
            continue
        current = lines[node.lineno - 1]
        span = lines[node.lineno - 1 : node.end_lineno or node.lineno]
        if any("#" in line for line in span):
            print(f"[WARN] Import comment needs manual review: {path}:{node.lineno}")
            continue
        indent = current[: len(current) - len(current.lstrip())]
        replacement = [indent + item + newline for item in new_text.splitlines()]
        edits.append((node.lineno - 1, node.end_lineno or node.lineno, replacement))
    return edits


def rewrite_dotted(text: str, moves: dict[str, str]) -> tuple[str, int]:
    """Replace dotted module names wherever they appear whole, and count the ones that changed.

    The leading guard matters as much as the trailing one: `scripts.foo` also sits inside
    `old_scripts.foo`, and rewriting that suffix would corrupt an unrelated module name.
    """
    changes = 0
    for old in sorted(moves, key=len, reverse=True):
        text, replaced = re.subn(rf"(?<![\w.]){re.escape(old)}(?![\w])", moves[old], text)
        changes += replaced
    return text, changes


def rewrite_source(source: str, path: Path, moves: dict[str, str]) -> tuple[str, int]:
    """One Python source with its imports and dotted names repointed, plus how many changed.

    This is the whole rewrite rule, so a caller holding text rather than a file (a move that has
    not been written yet) reads the same answer as `rewrite_file`.
    """
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as error:
        print(f"[WARN] Skipped unparsable Python: {path}: {error}")
        return source, 0

    lines = source.splitlines(keepends=True)
    edits = _import_edits(source, tree, path, moves)
    for start, end, replacement in sorted(edits, reverse=True):
        lines[start:end] = replacement
    updated, replaced = rewrite_dotted("".join(lines), moves)
    return updated, len(edits) + replaced


def _rewrite_file(path: Path, moves: dict[str, str], *, dry_run: bool) -> bool:
    with path.open("r", encoding="utf-8", newline="") as stream:
        source = stream.read()
    updated, _changes = rewrite_source(source, path, moves)

    if updated == source:
        return False
    print(f"[UPDATE] {path}")
    if not dry_run:
        with path.open("w", encoding="utf-8", newline="") as stream:
            stream.write(updated)
    return True


def _python_files(root: Path):
    for path in root.rglob("*.py"):
        if not any(part in EXCLUDED for part in path.parts):
            yield path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("scripts"), help="Python source tree to scan")
    parser.add_argument("--move", action="append", default=[], metavar="OLD=NEW", help="Dotted module path mapping")
    parser.add_argument("--dry-run", action="store_true", help="Report changed files without writing them")
    args = parser.parse_args()
    try:
        moves = _parse_moves(args.move)
    except ValueError as error:
        parser.error(str(error))
    if not args.root.is_dir():
        parser.error(f"Source root does not exist: {args.root}")

    changed = sum(_rewrite_file(path, moves, dry_run=args.dry_run) for path in _python_files(args.root))
    action = "would update" if args.dry_run else "updated"
    print(f"[OK] {action} {changed} Python files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
