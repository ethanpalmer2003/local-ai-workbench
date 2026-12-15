"""One extractor for the prose a text check reads, by file type.

Markdown outside its fences, Python docstrings and comments, batch comments and shell comments are
prose. String literals, inline code, link targets and code blocks are structure or data. The
typography, semicolon and unslop checks share this walk so one file type has one definition of prose.
"""

import ast
import io
import re
import tokenize
from collections.abc import Iterable

FENCE = re.compile(r"^\s{0,3}(```+|~~~+)")
INLINE_CODE = re.compile(r"(`+)(.+?)\1")
LINK_TARGET = re.compile(r"\]\([^)]*\)")
BATCH_COMMENT = re.compile(r"^\s*(?:rem|::)\s", re.IGNORECASE)
SHELL_COMMENT = re.compile(r"^\s*#")
SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def plain(line: str) -> str:
    """One line with code spans and link targets removed, keeping the words a reader reads."""
    return LINK_TARGET.sub("] ", INLINE_CODE.sub(" ", line))


def markdown_lines(text: str) -> list[tuple[int, str]]:
    """Numbered Markdown lines outside fenced code blocks."""
    text = text.removeprefix("\ufeff")
    lines: list[tuple[int, str]] = []
    fence = ""
    for number, line in enumerate(text.split("\n"), 1):
        marker = FENCE.match(line)
        if marker:
            opened = marker.group(1)[0]
            if not fence:
                fence = opened
            elif fence == opened:
                fence = ""
            continue
        if not fence:
            lines.append((number, line))
    return lines


def python_prose(text: str) -> list[tuple[int, str]]:
    """Numbered Python docstring and comment lines, never a string literal's data."""
    lines: list[tuple[int, str]] = []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if not isinstance(node, SCOPES):
                continue
            docstring = ast.get_docstring(node, clean=False)
            if not docstring:
                continue
            offset = node.body[0].lineno
            lines.extend((offset + index, line) for index, line in enumerate(docstring.splitlines()))
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError):
        return lines
    lines.extend((token.start[0], token.string) for token in tokens if token.type == tokenize.COMMENT)
    return lines


def comment_lines(text: str, marker: re.Pattern[str]) -> list[tuple[int, str]]:
    """Numbered lines from a comment format named by its own marker."""
    return [(number, line) for number, line in enumerate(text.split("\n"), 1) if marker.match(line)]


def rule_findings[Label](
    path: str, text: str, rules: Iterable[tuple[Label, str, re.Pattern[str]]]
) -> list[tuple[int, Label, str, str]]:
    """Line, rule label, rule name and matched text for every prose rule that matches."""
    found: list[tuple[int, Label, str, str]] = []
    rule_list = tuple(rules)
    for number, line in _prose_lines(path, text):
        cleaned = plain(line)
        for label, name, pattern in rule_list:
            for match in pattern.finditer(cleaned):
                found.append((number, label, name, match.group(0).strip()))
    return found


def _prose_lines(path: str, text: str) -> list[tuple[int, str]]:
    """The numbered prose lines one maintained text file carries."""
    if path.endswith(".md"):
        return markdown_lines(text)
    if path.endswith(".py"):
        return python_prose(text)
    if path.endswith(".bat"):
        return comment_lines(text, BATCH_COMMENT)
    if path.endswith(".sh"):
        return comment_lines(text, SHELL_COMMENT)
    return []
