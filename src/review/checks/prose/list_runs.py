"""List runs in maintained Markdown stop at the limit. group under headings instead of extending one list."""

import re

LIMIT = 5
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
GENERATED = re.compile(r"(?:^|/)GENERATED-")


def issues(relative: str, text: str) -> list[str]:
    """One finding per list run past the limit. Generated pages are exempt: their shape is their generator's."""
    if GENERATED.search(relative):
        return []
    found = []
    run = 0
    start = 0
    indent = -1
    in_fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            run = 0
            continue
        if not in_fence and ITEM.match(line):
            level = len(line) - len(line.lstrip())
            if level != indent:
                indent = level
                run = 0
                start = number
            run += 1
            if run == LIMIT + 1:
                found.append(
                    f"{relative}:{start}: list run exceeds {LIMIT} items; group under headings instead of extending it"
                )
        elif not in_fence and line[:1] in (" ", "\t") and line.strip():
            continue
        else:
            run = 0
            indent = -1
    return found
