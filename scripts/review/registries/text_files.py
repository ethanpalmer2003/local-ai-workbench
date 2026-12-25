"""One vocabulary for the text files the review checks read. A new suffix is added here.

the language corpus quotes third-party transcript text verbatim,
so its references are data, not our prose
"""

import argparse
import re
from collections.abc import Callable, Collection, Iterable, Iterator
from pathlib import Path

from scripts.review.core.config import REVIEW
from scripts.shared import file_sets

REFERENCE_VALUE = re.compile(r'("reference"\s*:\s*")([^"\\]*(?:\\.[^"\\]*)*)(")')
TextFinder = Callable[[Path, Collection[str]], list[str]]


def mask_corpus_references(path: str, text: str) -> str:
    """Blank quoted corpus references, keeping every line and column exactly where it was."""
    try:
        corpus = REVIEW.corpus_file.relative_to(REVIEW.root).as_posix()
    except ValueError:
        corpus = REVIEW.corpus_file.as_posix()
    if path != corpus:
        return text
    return REFERENCE_VALUE.sub(lambda match: match.group(1) + "x" * len(match.group(2)) + match.group(3), text)


def text_check_targets(
    argv: list[str] | None,
    description: str | None,
    skip: Collection[str] = frozenset(),
    *,
    root: Path | None = None,
    tracked: TextFinder | None = None,
) -> tuple[Path, list[str]]:
    """The repository root and the files to scan: the paths given, or every tracked text file.

    The two text checks read the same arguments and the same default set, so their entry point is owned
    once. A file a check must not scan itself is dropped whether it was named or discovered.
    an imported patch keeps the upstream prose it carries, so only our own text suffixes are read
    """
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("paths", nargs="*", help="files to check (default: every tracked text file)")
    args = parser.parse_args(argv)
    base = file_sets.git_root() if root is None else root
    if args.paths:
        return base, [path for path in args.paths if path not in skip and file_sets.is_text(path)]
    finder = file_sets.tracked_text_files if tracked is None else tracked
    return base, finder(base, skip)


def run_text_check(argv: list[str] | None, description: str | None, check: Callable[[Path, list[str]], int]) -> int:
    """Run one tracked-text check over the arguments it was given, or over every tracked text file."""
    root, paths = text_check_targets(argv, description)
    return check(root, paths)


def iter_text(root: Path, paths: Iterable[str]) -> Iterator[tuple[str, str]]:
    """Each readable text file as a path and its text, skipping files that cannot be read."""
    for path in paths:
        try:
            yield path, file_sets.read_text(root / path, errors="ignore")
        except OSError:
            continue


def report_result(found: int, total: int, fail: str, ok: str) -> int:
    """Print the check verdict and return its exit status."""
    if found:
        print(fail)
        return 1
    print(ok)
    return 0
