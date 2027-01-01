"""Extract the prose a text check reads, by file type.

Markdown outside fences, Python docstrings, comments and CLI help text, batch and shell comments,
and YAML lines are prose. String literals elsewhere, inline code, link targets and code blocks
are data. The typography, semicolon, unslop and technical-writing checks share this walk.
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
CLI_KEYWORDS = frozenset({"description", "epilog", "help"})
LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+")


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


def yaml_lines(text: str) -> list[tuple[int, str]]:
    """Numbered non-marker lines from a YAML document, prose or data alike."""
    lines: list[tuple[int, str]] = []
    for number, line in enumerate(text.removeprefix("\ufeff").split("\n"), 1):
        stripped = line.strip()
        if stripped and stripped not in {"---", "..."}:
            lines.append((number, line))
    return lines


def _doc_list_units(lines: list[str]) -> list[str]:
    """Bullet items with their continuation lines joined into separate units."""
    found: list[str] = []
    current: list[str] = []
    for line in lines:
        if LIST_ITEM.match(line):
            if current:
                found.append(" ".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        found.append(" ".join(current))
    return found


def docstring_units(text: str) -> list[tuple[int, str]]:
    """Docstring paragraphs and list items as line offset and text pairs."""
    found: list[tuple[int, str]] = []
    offset = 0
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            offset += 1
            continue
        if any(LIST_ITEM.match(line) for line in lines):
            found.extend((offset, unit) for unit in _doc_list_units(lines))
        else:
            found.append((offset, " ".join(lines)))
        offset += len(lines) + 1
    return found


def _string_constants(expression: ast.expr) -> list[ast.Constant]:
    """String constants one expression contributes, joining implicitly concatenated literals."""
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return [expression]
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Add):
        return _string_constants(expression.left) + _string_constants(expression.right)
    return []


def cli_strings(text: str) -> list[tuple[int, str]]:
    """Line and value of each literal argparse help, description or epilog string."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg not in CLI_KEYWORDS:
                continue
            for constant in _string_constants(keyword.value):
                if isinstance(constant.value, str):
                    found.append((constant.lineno, constant.value))
    return sorted(found)


def _cli_prose(text: str) -> list[tuple[int, str]]:
    """Numbered lines from Python CLI help literals, so word checks see the help a user reads."""
    lines: list[tuple[int, str]] = []
    for number, value in cli_strings(text):
        for index, line in enumerate(value.splitlines() or [""]):
            lines.append((number + index, line))
    return lines


def python_prose(text: str) -> list[tuple[int, str]]:
    """Numbered Python docstring, CLI help and comment lines, never other string data."""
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
    lines.extend(_cli_prose(text))
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError):
        return sorted(lines, key=lambda item: item[0])
    lines.extend((token.start[0], token.string) for token in tokens if token.type == tokenize.COMMENT)
    return sorted(lines, key=lambda item: item[0])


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
    if path.endswith(".yaml") or path.endswith(".yml"):
        return yaml_lines(text)
    if path.endswith(".bat"):
        return comment_lines(text, BATCH_COMMENT)
    if path.endswith(".sh"):
        return comment_lines(text, SHELL_COMMENT)
    return []
