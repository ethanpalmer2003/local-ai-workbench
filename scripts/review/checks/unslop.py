"""Reject deterministic AI-writing tells in prose: vocabulary, filler, vagueness and metaphor.

The semicolon and typography checks own punctuation. This check owns the word and phrase rules that
can be decided from one prose line: a bare AI vocabulary word, an unnamed authority, a phrase that
says "is" in three words, a chatbot offer, a praise opener, filler, a metaphor noun, or a plain-word
substitution. Rule numbers are stable ids, so a later TODO can name one without repeating it.

Fenced code, inline code, link targets, Python string literals and generated headers are structure or
data, not our prose, so they are not scanned. Markdown, Python docstrings and comments, batch comments
and shell comments are prose.
"""

import re
from pathlib import Path
from typing import NamedTuple

from scripts.review import prose
from scripts.review.registries import text_files
from scripts.shared import file_sets


class Rule(NamedTuple):
    """One deterministic prose rule from the unslop list: its id, name and matcher."""

    number: int
    name: str
    pattern: re.Pattern[str]


RULES = (
    Rule(
        5,
        "vague attribution",
        re.compile(
            r"\b(?:experts?|studies|research|observers?|critics?|analysts?) "
            r"(?:say|says|show|shows|suggest|suggests|believe|believes|agree|agrees)\b",
            re.IGNORECASE,
        ),
    ),
    Rule(
        7,
        "AI vocabulary",
        re.compile(
            r"\b(?:additionally|crucial|delve|enhance|foster|landscape|pivotal|showcase|testament|underscore|vibrant)\b",
            re.IGNORECASE,
        ),
    ),
    Rule(
        8,
        "state is or has",
        re.compile(r"\b(?:serves|stands) as\b|\bboasts\b|\bfeatures (?:a|an|the)\b", re.IGNORECASE),
    ),
    Rule(9, "not just X but Y", re.compile(r"\bnot just\b[^.\n]{0,100}\bbut\b", re.IGNORECASE)),
    Rule(
        20,
        "chatbot phrase",
        re.compile(
            r"\b(?:i hope this helps|let me know|happy to help|feel free to|is there anything else)\b", re.IGNORECASE
        ),
    ),
    Rule(
        22,
        "praise opener",
        re.compile(
            r"^\s*(?:[-*]\s*)?(?:great|excellent|perfect|absolutely|of course|sure|certainly|you're right|"
            r"that's right|good question)\b[,.!]?",
            re.IGNORECASE,
        ),
    ),
    Rule(
        23,
        "filler",
        re.compile(
            r"\b(?:in order to|it is important to note(?: that)?|it's important to note(?: that)?|"
            r"needless to say|as we all know|please note)\b",
            re.IGNORECASE,
        ),
    ),
    Rule(
        26,
        "abstract metaphor",
        re.compile(r"\b(?:substrate|wedge|nexus|scaffolding|paradigm|ratchet|north star|flywheel)\b", re.IGNORECASE),
    ),
    Rule(
        31,
        "plain word",
        re.compile(
            r"\b(?:utilize|utilizes|utilized|utilizing|leverage|leverages|leveraged|leveraging)\b", re.IGNORECASE
        ),
    ),
)


def findings(path: str, text: str) -> list[tuple[int, int, str, str]]:
    """Line, rule id, rule name and matched text for every deterministic prose tell."""
    found: list[tuple[int, int, str, str]] = []
    for number, line in prose.prose_lines(path, text):
        line = prose.plain(line)
        for rule in RULES:
            for match in rule.pattern.finditer(line):
                found.append((number, rule.number, rule.name, match.group(0).strip()))
    return found


def check(root: Path, paths: list[str]) -> int:
    found: list[tuple[str, int, int, str, str]] = []
    for path in paths:
        try:
            text = file_sets.read_text(root / path, errors="ignore")
        except OSError:
            continue
        found.extend((path, number, rule, name, text) for number, rule, name, text in findings(path, text))
    for path, number, rule, name, text in found:
        print(f"[FAIL] {path}:{number}: rule {rule} {name}: {text}")
    if found:
        print(f"[FAIL] Unslop: {len(found)} deterministic prose tell(s); rewrite each line")
        return 1
    print(f"[OK] Unslop: {len(paths)} file(s), no deterministic prose tells")
    return 0


def main(argv: list[str] | None = None) -> int:
    return text_files.run_text_check(argv, __doc__, check)


if __name__ == "__main__":
    raise SystemExit(main())
