"""The files a check reads: maintained Python, Markdown and batch sources."""

import argparse
from collections.abc import Callable
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared.file_sets import maintained_files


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


def check_parser(description: str | None) -> argparse.ArgumentParser:
    """A check parser with the shared positional path arguments."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("paths", nargs="*", help="files to check (default: every maintained Python file)")
    return parser
