"""Reuse a green commit-stage gate run at push when the tree and path set match."""

import json
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.shared import file_sets


def review_logs() -> Path:
    """Where every gate run writes its section record."""
    return project_cfg.STATE_DIR / "logs" / "shared" / "review"


def committed_sections(changed: list[str], folder: Path | None = None) -> set[str]:
    """Sections a green commit-stage run covered for this exact tree and path set.

    The commit hook stashes unstaged edits, so its run saw the index that became `HEAD`. Reuse is
    safe only when the pushed tree and the scoped path list match and nothing is uncommitted.
    """
    try:
        if file_sets.changed_since_head():
            return set()
    except file_sets.GitError:
        return set()
    tree = (file_sets.git_text_or_none("rev-parse", "HEAD^{tree}") or "").strip()
    if not tree:
        return set()
    wanted = sorted(set(changed))
    for path in sorted((folder or review_logs()).glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("stage") != "commit" or data.get("tree") != tree:
            continue
        if sorted(data.get("changed") or []) != wanted:
            continue
        return {str(item.get("section")) for item in data.get("sections", []) if item.get("status") == 0}
    return set()
