"""Keep authored prose within sentence, paragraph and line limits and reject duplicates.

Markdown paragraphs, list items and table cells, Python docstrings, CLI help text and YAML prose
share the limits. A duplicate sentence or paragraph repeats another file's text and belongs in one
owner instead. Over-limit sentences at or under the reviewed baseline count are accepted, not
findings. `--update` re-records that baseline.
"""

import argparse
import ast
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple

from scripts.review.core import prose
from scripts.review.core.config import REVIEW
from scripts.review.core.reuse import MAX_REPORTED
from scripts.shared import file_sets
from scripts.shared.section_output import emit_findings

MAX_SENTENCE_WORDS = 20
MAX_PARAGRAPH_WORDS = 100
MAX_LIST_WORDS = 60
BASELINE = REVIEW.sentence_baseline
MAX_MARKDOWN_LINE = 120
MAX_CLI_WORDS = 25
MAX_YAML_WORDS = 120
MIN_DUPLICATE_SENTENCE = 8
MIN_DUPLICATE_PARAGRAPH = 15
GENERATED_PAGE = re.compile(r"(?:^|/)GENERATED-[A-Z][A-Z0-9-]*\.md$")
LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
HORIZONTAL_RULE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,}|={3,})$")
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
DOC_SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


class Unit(NamedTuple):
    line: int
    kind: str
    text: str
    lines: tuple[str, ...]


def _preview(text: str) -> str:
    """One bounded line for a finding."""
    cleaned = " ".join(text.split())
    return cleaned if len(cleaned) <= 60 else cleaned[:57] + "..."


def _visible(text: str) -> str:
    """Words a reader sees, with inline code and link targets removed."""
    cleaned = re.sub(r"`[^`]*`", " ", text)
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cleaned)


def _sentences(text: str) -> list[str]:
    """Sentences in visible prose."""
    return [part.strip() for part in SENTENCE_BOUNDARY.split(_visible(text)) if part.strip()]


def _sentences_issues(relative: str, line: int, text: str) -> list[str]:
    """Overlong sentence findings for one prose unit."""
    found: list[str] = []
    for sentence in _sentences(text):
        count = len(sentence.split())
        if count > MAX_SENTENCE_WORDS:
            found.append(
                f"{relative}:{line}: sentence has {count} words, limit {MAX_SENTENCE_WORDS}: {_preview(sentence)}"
            )
    return found


def _line_kind(line: str) -> str:
    """Classify one stripped Markdown line as break, table, list or prose."""
    if HORIZONTAL_RULE.match(line) or line.startswith("#"):
        return "break"
    if line.startswith("|"):
        return "table"
    if LIST_ITEM.match(line):
        return "list"
    return "prose"


def _table_units(number: int, raw: str, line: str) -> list[Unit]:
    """One Unit per populated cell of a table row, skipping separator rows."""
    if set(line) <= set("|-: "):
        return []
    return [Unit(number, "cell", cell.strip(), (raw,)) for cell in line.strip("|").split("|") if cell.strip()]


def _list_unit(list_start: int, list_lines: list[str]) -> Unit:
    """A list item plus its continuation lines as one prose unit."""
    first = list_lines[0].strip()
    marker = LIST_ITEM.match(first)
    content = marker.group(1) if marker else first
    if len(list_lines) > 1:
        content += " " + " ".join(item.strip() for item in list_lines[1:])
    return Unit(list_start, "list", content, tuple(list_lines))


def _flush_paragraph(units: list[Unit], block: list[str], start: int) -> list[str]:
    """Append a buffered paragraph to the unit list and return an empty buffer."""
    if block:
        units.append(Unit(start, "paragraph", " ".join(item.strip() for item in block), tuple(block)))
    return []


def _flush_list(units: list[Unit], list_lines: list[str], list_start: int) -> list[str]:
    """Append a buffered list item to the unit list and return an empty buffer."""
    if list_lines:
        units.append(_list_unit(list_start, list_lines))
    return []


def _markdown_units(text: str) -> list[Unit]:
    """Paragraphs, list items and table cells with their source lines."""
    units: list[Unit] = []
    block: list[str] = []
    start = 0
    list_lines: list[str] = []
    list_start = 0
    for number, raw in prose.markdown_lines(text):
        line = raw.strip()
        kind = _line_kind(line) if line else "break"
        if kind in {"table", "break"}:
            block = _flush_paragraph(units, block, start)
            list_lines = _flush_list(units, list_lines, list_start)
            if kind == "table":
                units.extend(_table_units(number, raw, line))
            continue
        if kind == "list":
            block = _flush_paragraph(units, block, start)
            list_lines = _flush_list(units, list_lines, list_start)
            list_lines = [raw]
            list_start = number
            continue
        if list_lines:
            list_lines.append(raw)
            continue
        if not block:
            start = number
        block.append(raw)
    _flush_paragraph(units, block, start)
    _flush_list(units, list_lines, list_start)
    return units


def _markdown_issues(relative: str, text: str, *, sentences: bool | None = None) -> list[str]:
    """Sentence, paragraph and wrap findings in one Markdown file.

    `sentences` selects one family: True for sentence findings only, False for the rest, None for both.
    """
    found: list[str] = []
    for unit in _markdown_units(text):
        if sentences is not True and unit.kind in {"paragraph", "list"}:
            count = len(_visible(unit.text).split())
            limit = MAX_PARAGRAPH_WORDS if unit.kind == "paragraph" else MAX_LIST_WORDS
            if count > limit:
                label = "paragraph" if unit.kind == "paragraph" else "list item"
                found.append(f"{relative}:{unit.line}: {label} has {count} words, limit {limit}")
        if sentences is not False:
            found.extend(_sentences_issues(relative, unit.line, unit.text))
        if sentences is True or unit.kind != "paragraph":
            continue
        for offset, line in enumerate(unit.lines):
            if len(line) > MAX_MARKDOWN_LINE and len(prose.plain(line.strip()).strip()) > MAX_MARKDOWN_LINE:
                found.append(
                    f"{relative}:{unit.line + offset}: line has {len(line)} characters, "
                    f"limit {MAX_MARKDOWN_LINE}; wrap the prose"
                )
    return found


def _yaml_value(line: str) -> str:
    """The scalar or comment text one YAML line carries."""
    stripped = line.strip()
    if stripped.startswith("#"):
        return stripped.lstrip("#").strip()
    if ":" in stripped:
        stripped = stripped.split(":", 1)[1].strip()
    stripped = re.sub(r"^[-+]\s+", "", stripped).strip()
    return "" if stripped in {"|", ">", "|-", ">-", "|+", ">+"} else stripped


def _yaml_issues(relative: str, text: str) -> list[str]:
    """Sentence and value limits over YAML prose lines."""
    found: list[str] = []
    for number, line in prose.yaml_lines(text):
        value = _yaml_value(line)
        if not value or len(value.split()) < 2:
            continue
        count = len(_visible(value).split())
        if count > MAX_YAML_WORDS:
            found.append(f"{relative}:{number}: YAML value has {count} words, limit {MAX_YAML_WORDS}")
        found.extend(_sentences_issues(relative, number, value))
    return found


def _cli_issues(relative: str, text: str) -> list[str]:
    """Word and sentence limits over Python argparse help and description literals."""
    found: list[str] = []
    for number, value in prose.cli_strings(text):
        count = len(_visible(value).split())
        if count > MAX_CLI_WORDS:
            found.append(f"{relative}:{number}: CLI text has {count} words, limit {MAX_CLI_WORDS}: {_preview(value)}")
        found.extend(_sentences_issues(relative, number, value))
    return found


def _normalized(text: str) -> str:
    """Comparable prose with markdown, code ticks, URLs and ends stripped."""
    cleaned = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    cleaned = re.sub(r"https?://\S+", " ", cleaned)
    cleaned = " ".join(cleaned.replace("`", "").lower().split())
    return cleaned.strip(" .,;:!?()[]\"'")


def _entry(kind: str, relative: str, line: int, text: str) -> tuple[str, str, str, int, str] | None:
    """A normalized duplicate candidate when the text meets its minimum word count."""
    normalized = _normalized(text)
    minimum = MIN_DUPLICATE_SENTENCE if kind == "sentence" else MIN_DUPLICATE_PARAGRAPH
    if len(normalized.split()) < minimum:
        return None
    return kind, normalized, relative, line, text


def _markdown_entries(relative: str, text: str) -> list[tuple[str, str, str, int, str]]:
    """Duplicate candidates from Markdown paragraphs, list items and cells."""
    entries: list[tuple[str, str, str, int, str]] = []
    for unit in _markdown_units(text):
        for sentence in _sentences(unit.text):
            item = _entry("sentence", relative, unit.line, sentence)
            if item:
                entries.append(item)
        if unit.kind == "paragraph" and len(_sentences(unit.text)) > 1:
            item = _entry("paragraph", relative, unit.line, unit.text)
            if item:
                entries.append(item)
    return entries


def _python_entries(relative: str, text: str) -> list[tuple[str, str, str, int, str]]:
    """Duplicate candidates from Python docstrings."""
    entries: list[tuple[str, str, str, int, str]] = []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return entries
    for node in ast.walk(tree):
        if not isinstance(node, DOC_SCOPES):
            continue
        docstring = ast.get_docstring(node, clean=True)
        if not docstring:
            continue
        line = node.body[0].lineno if getattr(node, "body", None) else 1
        for offset, unit in prose.docstring_units(docstring):
            for sentence in _sentences(unit):
                item = _entry("sentence", relative, line + offset, sentence)
                if item:
                    entries.append(item)
            if len(_sentences(unit)) > 1:
                item = _entry("paragraph", relative, line + offset, unit)
                if item:
                    entries.append(item)
    return entries


def _document_entries(relative: str, text: str) -> list[tuple[str, str, str, int, str]]:
    """Duplicate candidates as (kind, normalized, relative, line, sample)."""
    if relative.endswith(".md"):
        return _markdown_entries(relative, text)
    if relative.endswith(".py"):
        return _python_entries(relative, text)
    return []


def _duplicate_issues(documents: Iterable[tuple[str, str]]) -> list[str]:
    """Sentences and paragraphs repeated across or within maintained prose documents."""
    groups: dict[tuple[str, str], list[tuple[str, int, str]]] = defaultdict(list)
    for relative, text in documents:
        for kind, normalized, path, line, sample in _document_entries(relative, text):
            groups[(kind, normalized)].append((path, line, sample))
    found: list[str] = []
    for (kind, _normalized_key), rows in sorted(groups.items()):
        if len(rows) < 2:
            continue
        ordered = sorted(rows)
        first_path, first_line, _sample = ordered[0]
        for path, line, sample in ordered[1:]:
            found.append(f"{path}:{line}: duplicate {kind} of {first_path}:{first_line}: {_preview(sample)}")
    return found


def _maintained_documents() -> list[tuple[str, str]]:
    """Markdown and Python documents the prose checks own."""
    documents: list[tuple[str, str]] = []
    for path in file_sets.maintained_files():
        if path.suffix not in {".md", ".py"}:
            continue
        relative = REVIEW.relative(path)
        if path.suffix == ".md" and GENERATED_PAGE.search(relative):
            continue
        documents.append((relative, file_sets.read_text(path, errors="replace")))
    return documents


def _yaml_documents() -> list[tuple[str, str]]:
    """Tracked YAML files under scripts, where authored configuration prose lives."""
    documents: list[tuple[str, str]] = []
    for path in file_sets.tracked_files():
        if path.suffix not in {".yaml", ".yml"}:
            continue
        relative = REVIEW.relative(path)
        if relative.startswith("scripts/"):
            documents.append((relative, file_sets.read_text(path, errors="replace")))
    return documents


def _load_baseline() -> dict[str, int]:
    """The accepted over-limit sentence count per file, so a file the baseline does not hold may carry none."""
    if not BASELINE.is_file():
        return {}
    try:
        payload = json.loads(BASELINE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    files = payload.get("files")
    return {str(key): int(value) for key, value in files.items()} if isinstance(files, dict) else {}


def _save_baseline(counts: dict[str, int]) -> None:
    """Write the accepted over-limit sentence counts, keeping only files that carry one."""
    accepted = {path: count for path, count in sorted(counts.items()) if count}
    BASELINE.write_text(json.dumps({"files": accepted}, indent=1) + "\n", encoding="utf-8")


def _sentence_by_file(
    documents: Iterable[tuple[str, str]], yaml_documents: Iterable[tuple[str, str]]
) -> dict[str, list[str]]:
    """Over-limit sentence findings per file, from Markdown, CLI text and YAML alike."""
    by_file: dict[str, list[str]] = {}
    for relative, text in documents:
        if relative.endswith(".md"):
            by_file[relative] = _markdown_issues(relative, text, sentences=True)
        elif relative.endswith(".py"):
            by_file[relative] = [issue for issue in _cli_issues(relative, text) if ": sentence has " in issue]
    for relative, text in yaml_documents:
        by_file[relative] = [issue for issue in _yaml_issues(relative, text) if ": sentence has " in issue]
    return {path: issues for path, issues in by_file.items() if issues}


def _sentence_census(documents: Iterable[tuple[str, str]], yaml_documents: Iterable[tuple[str, str]]) -> dict[str, int]:
    """Over-limit sentence counts per file, keeping only files that carry one."""
    return {path: len(issues) for path, issues in _sentence_by_file(documents, yaml_documents).items()}


def _over_baseline(by_file: dict[str, list[str]], baseline: dict[str, int]) -> list[str]:
    """Sentence findings in files carrying more than their accepted baseline count."""
    return [issue for path, issues in by_file.items() if len(issues) > baseline.get(path, 0) for issue in issues]


def _scan() -> tuple[list[str], int]:
    """Every prose economy finding across maintained prose, CLI text and scripts YAML."""
    documents = _maintained_documents()
    yaml_documents = _yaml_documents()
    baseline = _load_baseline()
    found: list[str] = _over_baseline(_sentence_by_file(documents, yaml_documents), baseline)
    for relative, text in documents:
        if relative.endswith(".md"):
            found.extend(_markdown_issues(relative, text, sentences=False))
        elif relative.endswith(".py"):
            found.extend(issue for issue in _cli_issues(relative, text) if ": sentence has " not in issue)
    for relative, text in yaml_documents:
        found.extend(issue for issue in _yaml_issues(relative, text) if ": sentence has " not in issue)
    found.extend(_duplicate_issues(documents))
    files = len(documents) + len(yaml_documents)
    return sorted(set(found)), files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="re-record the accepted sentence counts")
    args = parser.parse_args(argv)
    if args.update:
        counts = _sentence_census(_maintained_documents(), _yaml_documents())
        _save_baseline(counts)
        print(f"[OK] accepted {sum(counts.values())} over-limit sentence(s) in {len(counts)} file(s)")
        return 0
    issues, files = _scan()
    emit_findings(issues[:MAX_REPORTED])
    if len(issues) > MAX_REPORTED:
        print(f"[WARN] {len(issues) - MAX_REPORTED} further findings; output bounded at {MAX_REPORTED}")
    if issues:
        print(f"[FAIL] Prose economy: findings={len(issues)} files={files} shown={min(len(issues), MAX_REPORTED)}")
        return 1
    print(f"[OK] Prose economy: files={files} findings=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
