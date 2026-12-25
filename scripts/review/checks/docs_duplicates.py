"""Cross-document duplicate sentences: a fact stated twice drifts twice."""

import re
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets

MD_LINK_TEXT = re.compile(r"\[([^\]]*)\]\([^)]*\)")
INLINE_CODE = re.compile(r"`([^`]*)`")
NON_WORD = re.compile(r"[^a-z0-9 ]+")
LIST_ENTRY = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
DUPLICATE_MIN_WORDS = 5


def _normalized_sentence(sentence: str) -> str:
    """One sentence as plain words, so copies compare equal despite link styling. code keeps its value."""
    text = MD_LINK_TEXT.sub(r"\1", sentence)
    text = INLINE_CODE.sub(r"\1", text)
    return " ".join(NON_WORD.sub(" ", text.lower()).split())


def _line_units(stripped: str) -> list[str]:
    """The sentences a prose line, list entry or table row states, one cell at a time."""
    if stripped.startswith("|"):
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= {"-", ":", " "} for cell in cells if cell):
            return []
        return [part for cell in cells for part in _split_sentences(cell)]
    return _split_sentences(LIST_ENTRY.sub(r"\1", stripped))


def _split_sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.!?])\s+", text)


def duplicate_sentence_issues(files: list[Path]) -> list[str]:
    """The same long sentence in two documents is drift waiting to happen: state it once, link elsewhere."""
    seen: dict[str, tuple[str, int]] = {}
    issues = []
    for path in files:
        if path.suffix != ".md" or path.name.startswith("GENERATED-"):
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        in_fence = False
        text = file_sets.read_text(path, encoding="utf-8-sig", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            stripped = line.lstrip()
            if in_fence or stripped.startswith("#"):
                continue
            for part in _line_units(stripped):
                normalized = _normalized_sentence(part)
                if len(normalized.split()) < DUPLICATE_MIN_WORDS:
                    continue
                if normalized in seen:
                    other, other_line = seen[normalized]
                    if other != relative:
                        issues.append(f"{relative}:{number}: sentence duplicates {other}:{other_line}")
                else:
                    seen[normalized] = (relative, number)
    return issues
