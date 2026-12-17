"""Reject docstrings over 99 words or with orphan single-line paragraphs.

A docstring stays under 100 words, so 99 words is the ceiling. After the first paragraph, a
single-line paragraph is an orphan when it is not a structural line (list, heading, table, fence
or rule) and not a complete sentence, because that shape means a stray fragment was split out and
belongs merged into a neighbor.
"""

import ast
import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.core.sources import check_parser, check_targets
from scripts.shared.section_output import emit_findings

MAX_WORDS = 99
STRUCTURAL = re.compile(r"^(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|\||```|={3,}|-{3,})")


class Docstring(NamedTuple):
    relative: str
    line: int
    label: str
    text: str


def _word_count(text: str) -> int:
    """Whitespace-delimited words in a docstring."""
    return len(text.split())


def _paragraphs(text: str) -> list[str]:
    """Docstring paragraphs separated by blank lines."""
    return [part.strip() for part in re.split(r"\n\s*\n", text.strip()) if part.strip()]


def _complete_sentence(line: str) -> bool:
    """A capitalized or code-led line that ends with sentence punctuation."""
    return not line[:1].islower() and line.rstrip().endswith((".", "!", "?"))


def _orphan_paragraphs(text: str) -> list[str]:
    """Single-line post-first paragraphs that are not structural and read as fragments."""
    found: list[str] = []
    for paragraph in _paragraphs(text)[1:]:
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if len(lines) != 1:
            continue
        line = lines[0]
        if not STRUCTURAL.match(line) and not _complete_sentence(line):
            found.append(line)
    return found


def _label(node: ast.AST) -> str:
    if isinstance(node, ast.Module):
        return "module"
    kind = "class" if isinstance(node, ast.ClassDef) else "function"
    return f"{kind} {getattr(node, 'name', '<module>')}"


def _docstrings(path: Path) -> Iterable[Docstring]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        text = ast.get_docstring(node, clean=True)
        if not text:
            continue
        line = node.body[0].lineno if getattr(node, "body", None) else 1
        yield Docstring(REVIEW.relative(path), line, _label(node), text)


def _findings(docstring: Docstring) -> list[str]:
    found: list[str] = []
    words = _word_count(docstring.text)
    if words > MAX_WORDS:
        found.append(
            f"{docstring.relative}:{docstring.line}: {docstring.label} docstring has {words} words, limit {MAX_WORDS}"
        )
    for line in _orphan_paragraphs(docstring.text):
        preview = line if len(line) <= 60 else line[:57] + "..."
        found.append(f"{docstring.relative}:{docstring.line}: {docstring.label} docstring orphan paragraph: {preview}")
    return found


def _scan(paths: Iterable[Path] | None = None) -> list[str]:
    """Every docstring finding across maintained Python files or the supplied paths."""
    files = check_targets([], (".py",)) if paths is None else [path for path in paths if path.suffix == ".py"]
    found: list[str] = []
    for path in sorted(files):
        for docstring in _docstrings(path):
            found.extend(_findings(docstring))
    return found


def main(argv: list[str] | None = None) -> int:
    args = check_parser(__doc__).parse_args(argv)
    files = check_targets(args.paths, (".py",))
    issues = _scan(files)
    emit_findings(issues[:MAX_REPORTED])
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further findings; output bounded at {MAX_REPORTED}")
    if issues:
        print(
            f"[FAIL] Docstrings: findings={len(issues)} files={len(files)} "
            f"shown={min(len(issues), MAX_REPORTED)} max_words={MAX_WORDS}"
        )
        return 1
    print(f"[OK] Docstrings: files={len(files)} findings=0 max_words={MAX_WORDS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
