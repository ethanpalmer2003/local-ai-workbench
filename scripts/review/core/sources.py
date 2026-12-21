"""The files a check reads: maintained Python, Markdown and batch sources."""

import argparse
import ast
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import maintained_files
from scripts.shared.import_graph import ast_parse_text_or_file


def top_level_functions(node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Module-level functions and class methods, skipping functions nested inside functions."""
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            found.append(child)
        else:
            found.extend(top_level_functions(child))
    return found


def count_sites[T](paths: list[Path], sites: Callable[[ast.Module], Iterable[T]]) -> Counter[T]:
    """Count one kind of AST site across parsed Python files."""
    counts: Counter[T] = Counter()
    for path in paths:
        tree = ast_parse_text_or_file(path)
        if tree is not None:
            counts.update(sites(tree))
    return counts


def check_targets(
    argv: list[str] | None, suffixes: tuple[str, ...], *, maintained: Callable[[], list[Path]] | None = None
) -> list[Path]:
    """The files a section reads: its positional arguments when given, otherwise the whole tree.

    A section takes repo-relative paths so the scoped run reads only the change, while the full run
    passes nothing and keeps its whole-tree guarantee.
    """
    if argv:
        return [project_cfg.BASE_DIR / path for path in argv]
    provided = maintained_files if maintained is None else maintained
    return [path for path in provided() if path.suffix in suffixes]


def check_parser(
    description: str | None, help_text: str = "files to check (default: every maintained Python file)"
) -> argparse.ArgumentParser:
    """A check parser with the shared positional path arguments."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("paths", nargs="*", help=help_text)
    return parser
