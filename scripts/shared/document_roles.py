"""Document roles shared by the docs gate and the Workbench Markdown review."""

import re

RUNNING_LIST_PATHS = (
    r"notes/(?:TODO|OPEN-QUESTIONS-RESOLVED|UPSTREAM-INDEX)\.md",
    r"scripts/tests/notes/(?:STATUS-INDEX|STATUS-EVIDENCE-INDEX|OUTCOMES|ESTIMATES)\.md",
)
ROLE_RULES = (
    ("hub", r"(?:.*/)?(?:README|AGENTS)\.md"),
    ("agent rule", r".*AGENTS\.md|\.agents/.*\.md"),
    ("review record", r"notes/REVIEWS\.md"),
    ("generated page", r".*/GENERATED-[A-Z][A-Z0-9-]*\.md"),
    ("running list", "|".join(RUNNING_LIST_PATHS)),
    ("note", r"notes/.*\.md"),
    ("component guide", r"scripts/(?:[^/]+/)+[A-Z][A-Z0-9-]*\.md"),
)


def document_role(relative: str) -> str | None:
    """The role a document's home and basename give it, or None when it matches no known kind."""
    for role, pattern in ROLE_RULES:
        if re.fullmatch(pattern, relative):
            return role
    return None
