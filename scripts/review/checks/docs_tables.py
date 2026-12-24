"""Docs checks for table shape and section length, split from docs.py by size."""

import re

from scripts.review.tools.docs_report import prose_words

TABLE_ROW_LIMIT = 20
SECTION_WORD_LIMIT = 250
UNCAPPED = frozenset({".agents/skills/custom/failure-modes/SKILL.md", ".agents/rules/RESTRICTIONS.md"})
RUNNING_LIST_PATHS = (
    r"notes/(?:TODO|OPEN-QUESTIONS-RESOLVED|UPSTREAM-INDEX|GROUPINGS-INDEX)\.md",
    r"scripts/tests/notes/(?:STATUS-INDEX|STATUS-EVIDENCE-INDEX|OUTCOMES|ESTIMATES)\.md",
)
GENERATED_NAME = re.compile(r"(?:^|/)GENERATED-[A-Z][A-Z0-9-]*\.md$")
HEADING_LINE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
ROLE_RULES = (
    ("hub", r"(?:.*/)?(?:README|AGENTS)\.md"),
    ("agent rule", r".*AGENTS\.md|\.agents/.*\.md"),
    ("review record", r"notes/REVIEWS\.md"),
    ("generated page", r".*/GENERATED-[A-Z][A-Z0-9-]*\.md"),
    ("running list", "|".join(RUNNING_LIST_PATHS)),
    ("note", r"notes/.*\.md"),
    ("component guide", r"scripts/(?:[^/]+/)+[A-Z][A-Z0-9-]*\.md"),
)


def _document_role(relative: str) -> str | None:
    """The role a document's home and basename give it, or None when it matches no known kind."""
    for role, pattern in ROLE_RULES:
        if re.fullmatch(pattern, relative):
            return role
    return None


def _table_issues(relative: str, text: str) -> list[str]:
    """A Markdown table row has as many cells as its header, so a merged row cannot hide an entry.

    Two rows written on one line render as one unreadable row and the second entry disappears from the
    count a reader scans by. A row holding `||` or a stray pipe is the same defect. One table also stops
    at the row limit, so a long inventory groups under headings instead of scrolling forever.
    """
    if relative in UNCAPPED or GENERATED_NAME.search(relative):
        return []
    issues: list[str] = []
    expected: int | None = None
    fence = False
    table_start = 0
    data_rows = 0
    seen_separator = False

    def close_table() -> None:
        if expected is not None and seen_separator and data_rows > TABLE_ROW_LIMIT:
            issues.append(
                f"{relative}:{table_start}: table has {data_rows} data rows over the {TABLE_ROW_LIMIT} limit; "
                "split it under headings"
            )

    for number, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            close_table()
            expected = None
            continue
        if fence or not line.lstrip().startswith("|"):
            close_table()
            expected = None
            continue
        cells = line.strip().strip("|").count("|") + 1
        if expected is None:
            expected = cells
            table_start = number
            data_rows = 0
            seen_separator = False
            continue
        if set(line.strip()) <= {"|", "-", " ", ":"}:
            seen_separator = True
            continue
        data_rows += 1
        if cells != expected:
            issues.append(f"{relative}:{number}: table row has {cells} cells, header has {expected}")
    close_table()
    return issues


def _section_issues(relative: str, text: str) -> list[str]:
    """One heading carries a bounded stretch of prose, so a long section splits under subheadings."""
    if relative in UNCAPPED or GENERATED_NAME.search(relative) or _document_role(relative) == "running list":
        return []
    issues: list[str] = []
    title = "preamble"
    start = 1
    body: list[str] = []
    fence = False

    def close_section() -> None:
        words = prose_words("\n".join(line for line in body if not line.lstrip().startswith("|")))
        if words > SECTION_WORD_LIMIT:
            issues.append(
                f"{relative}:{start}: section '{title[:60]}' has {words} words over the {SECTION_WORD_LIMIT} limit; "
                "split it under subheadings"
            )

    for number, line in enumerate(text.split("\n"), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            body.append(line)
            continue
        heading = HEADING_LINE.match(line) if not fence else None
        if heading:
            close_section()
            title = heading.group(2)
            start = number
            body = []
        else:
            body.append(line)
    close_section()
    return issues
