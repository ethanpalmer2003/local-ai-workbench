"""Deterministic document value and mergeability evaluation for the Workbench docs review."""

import re
from collections import Counter
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import unquote

MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
WORD = re.compile(r"[a-z0-9]{4,}")
MIN_SHARED_LINES = 2
MIN_JACCARD = 0.4
MAX_MERGE_CANDIDATES = 8
ACTION_LABELS = {"keep": "Keep", "review": "Review"}
ALWAYS_KEEP = {
    "generated": "Generated; regenerate instead of editing",
    "rule": "Agent instruction or template",
    "yaml": "Structured config or data",
}
LINKED_KEEP = {
    "guide": ("Referenced guide", "Guide has no inbound Markdown link"),
    "list": ("Linked living list; keep current", "Living list has no inbound Markdown link"),
    "note": ("Linked note; owner page", "Note has no inbound Markdown link"),
    "readme": ("Folder navigation", "Readme has no inbound Markdown link"),
    "results": ("Linked measurement reference; refresh when inputs change", "Result has no inbound Markdown link"),
}


class DocumentRow(TypedDict):
    """One maintained document shown in the Workbench review table."""

    path: str
    folder: str
    title: str
    reader: str
    role: str
    category: str
    lines: int
    words: int
    text: str
    inbound_links: int
    action: str
    action_label: str
    reason: str


def _inbound_links(rows: list[DocumentRow], base: Path) -> Counter[str]:
    """Count Markdown links pointing at each maintained document."""
    known = {row["path"] for row in rows}
    inbound: Counter[str] = Counter()
    for row in rows:
        source = base / row["path"]
        for match in MARKDOWN_LINK.finditer(row["text"]):
            raw = match.group(1).strip("<>").split(" ")[0]
            target = unquote(raw).partition("#")[0]
            if not target or re.match(r"^[a-z]+:", target, re.I) or not target.endswith(".md"):
                continue
            destination = (source.parent / target).resolve()
            try:
                key = destination.relative_to(base.resolve()).as_posix()
            except ValueError:
                continue
            if key in known and key != row["path"]:
                inbound[key] += 1
    return inbound


def _action(row: DocumentRow, inbound: int) -> tuple[str, str]:
    """Keep or review recommendation for one document, with its reason."""
    category = row["category"]
    always = ALWAYS_KEEP.get(category)
    if always is not None:
        return "keep", always
    linked = LINKED_KEEP.get(category)
    if linked is None:
        return "review", "Uncategorized"
    if inbound > 0 or (category == "readme" and not row["path"].endswith("/README.md")):
        return "keep", linked[0]
    return "review", linked[1]


def _content_lines(text: str) -> set[str]:
    lines: set[str] = set()
    for raw in text.splitlines():
        line = raw.strip()
        if len(line) >= 40 and not line.startswith(("#", "|", "```", "~~~")):
            lines.add(line)
    return lines


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def _merge_candidates(rows: list[DocumentRow]) -> list[dict[str, Any]]:
    """Document pairs with substantial shared lines or wording, strongest first."""
    line_sets = {row["path"]: _content_lines(row["text"]) for row in rows}
    word_sets = {row["path"]: _words(row["text"]) for row in rows}
    categories = {row["path"]: row["category"] for row in rows}
    paths = sorted(line_sets)
    found: list[dict[str, Any]] = []
    for index, left in enumerate(paths):
        left_lines, left_words = line_sets[left], word_sets[left]
        for right in paths[index + 1 :]:
            if categories[left] in {"rule", "yaml"} or categories[right] in {"rule", "yaml"}:
                continue
            right_lines, right_words = line_sets[right], word_sets[right]
            if not left_words or not right_words:
                continue
            shared = len(left_lines & right_lines)
            union = len(left_words | right_words)
            jaccard = len(left_words & right_words) / union if union else 0.0
            if shared < MIN_SHARED_LINES and jaccard < MIN_JACCARD:
                continue
            line_ratio = shared / max(1, min(len(left_lines), len(right_lines)))
            similarity = round(max(jaccard, line_ratio), 2)
            found.append(
                {
                    "documents": [left, right],
                    "shared_lines": shared,
                    "similarity": similarity,
                    "reason": "shared lines" if shared >= MIN_SHARED_LINES else "similar wording",
                }
            )
    found.sort(key=lambda item: (-item["similarity"], -item["shared_lines"], item["documents"]))
    return found[:MAX_MERGE_CANDIDATES]


def evaluate(rows: list[DocumentRow], base: Path) -> dict[str, Any]:
    """Attach value recommendations to rows and return the evaluation summary."""
    inbound = _inbound_links(rows, base)
    counts: Counter[str] = Counter()
    for row in rows:
        links = inbound[row["path"]]
        action, reason = _action(row, links)
        row["inbound_links"] = links
        row["action"] = action
        row["action_label"] = ACTION_LABELS[action]
        row["reason"] = reason
        counts[action] += 1
    return {
        "keep": counts["keep"],
        "review": counts["review"],
        "unlinked": sum(1 for row in rows if row["inbound_links"] == 0 and row["category"] not in {"rule", "yaml"}),
        "merge_candidates": _merge_candidates(rows),
    }
