"""Reject deterministic technical-writing mistakes in prose.

The pstack `technical-writing` skill has judgment rules for rhythm, document mode, voice and
sentence meaning. These rules are decided from one line: every Markdown page needs one level-one
heading, and prose must not use clipped forms or vague speed and effort words.
"""

import re
from pathlib import Path

from scripts.review.core import prose
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.registries import text_files
from scripts.shared.section_output import emit_findings

HEADING = re.compile(r"^#\s")
RULES = (
    ("etc", re.compile(r"\betc\.", re.IGNORECASE)),
    ("optional-s", re.compile(r"\(s\)", re.IGNORECASE)),
    ("vague-word", re.compile(r"\b(?:simply|easy|quickly)\b", re.IGNORECASE)),
)


def _heading_findings(path: str, text: str) -> list[tuple[int, str, str]]:
    """Missing or extra level-one headings in one Markdown page, fenced code excluded."""
    if not path.endswith(".md"):
        return []
    headings = [(number, line) for number, line in prose.markdown_lines(text) if HEADING.match(line)]
    if len(headings) == 1:
        return []
    if not headings:
        return [(1, "single-h1", "missing level-one heading")]
    return [(number, "single-h1", line.strip()[:80]) for number, line in headings[1:]]


def prose_findings(path: str, text: str) -> list[tuple[int, str, str]]:
    """Line, rule kind and matched text for the deterministic prose rules alone."""
    matched = prose.rule_findings(path, text, ((kind, kind, pattern) for kind, pattern in RULES))
    return [(number, kind, found) for number, kind, _name, found in matched]


def _findings(path: str, text: str) -> list[tuple[int, str, str]]:
    """Line, rule kind and matched text for every deterministic finding in one file."""
    text = text.removeprefix("\ufeff")
    found = _heading_findings(path, text)
    found.extend(prose_findings(path, text))
    return sorted(found)


def _check(root: Path, paths: list[str]) -> int:
    found: list[tuple[str, int, str, str]] = []
    for path, text in text_files.iter_text(root, paths):
        found.extend((path, number, kind, text) for number, kind, text in _findings(path, text))
    issues = [f"{path}:{number}: technical-writing {kind}: {text}" for path, number, kind, text in found]
    emit_findings(issues[:MAX_REPORTED])
    return text_files.report_result(
        len(found),
        len(paths),
        f"[FAIL] Technical writing: {len(found)} finding(s) in {len(paths)} files; rewrite each line",
        f"[OK] Technical writing: {len(paths)} files, no deterministic findings",
    )


def main(argv: list[str] | None = None) -> int:
    """Check prose in every tracked text file, or the paths given."""
    return text_files.run_text_check(argv, __doc__, _check)


if __name__ == "__main__":
    raise SystemExit(main())
