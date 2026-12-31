"""Reuse green commit-stage gate runs at push, composing them across unpushed commits."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.config.comfyui.workflow_overrides import is_workflow_json
from scripts.review.core.config import REVIEW
from scripts.shared import file_sets
from scripts.tools import push_schedule

PYTHON_SECTIONS = frozenset(
    {
        "annotations",
        "bare any",
        "type casts",
        "json boundaries",
        "line length",
        "lint",
        "types",
        "formatting",
        "comments",
        "docstrings",
        "dead code",
        "duplicates",
        "dynamic imports",
        "walrus",
        "semicolons",
        "unslop",
        "technical writing",
        "expression",
        "nested calls",
        "output",
        "hardcoded paths",
        "network timeouts",
        "overlay access",
        "taxonomy",
        "cohesion",
        "one way",
        "timing contract",
        "option sprawl",
        "visibility",
        "prose economy",
        "skip policy",
        "general specific",
        "specific regressions",
        "model lookups",
        "test coupling",
        "test duplicates",
        "import floors",
    }
)
MARKDOWN_SECTIONS = frozenset(
    {
        "typography",
        "semicolons",
        "unslop",
        "technical writing",
        "spelling variants",
        "spelling",
        "prose economy",
        "general specific",
        "uncited numbers",
    }
)
FRONTEND_SUFFIXES = frozenset({".js", ".css", ".html", ".cjs", ".ts"})
PUSH_ONLY_SECTIONS = frozenset({"cohesion", "hardcoded paths", "option sprawl", "taxonomy", "types"})
PERIODIC_SECTIONS = frozenset(
    {"advisories", "dead code", "inventory", "one way", "output", "prose economy", "visibility"}
)
FAST_PERIODIC_SECTIONS = frozenset({"advisories", "inventory", "one way", "prose economy"})
ENV_SECTIONS = frozenset({"inventory", "advisories", "deptry", "lock check", "local state"})
LOCAL_SECTIONS = frozenset({"local state"}) | ENV_SECTIONS
MAX_REPORTED = 40
NEVER_REUSED = frozenset({"local state"}) | PUSH_ONLY_SECTIONS | ENV_SECTIONS | PERIODIC_SECTIONS


def _test_coupling_sections(paths: list[str], suffixes: set[str]) -> set[str]:
    """Sections added when the change touches test-coupling sources or their baseline."""
    if "scripts/review/registries/test-coupling-baseline.json" in paths:
        return {"test coupling"}
    if not suffixes & {".js", ".cjs", ".mjs"}:
        return set()
    return {"test coupling"} if any(path.startswith("scripts/tests/") for path in paths) else set()


def touched_sections(paths: list[str]) -> set[str]:
    """The sections whose inputs changed: a rename of batch files needs layout and docs only."""
    sections = {
        "layout",
        "docs",
        "platform boundaries",
        "single-owner tokens",
        "private data",
        "package markers",
        "mirror audit",
        "cohesion",
        "model references",
        "model sync",
        "message durability",
        "version pins",
    }
    suffixes = {Path(path).suffix.lower() for path in paths}
    if ".py" in suffixes:
        sections |= PYTHON_SECTIONS
        sections.add("inventory")
    if ".md" in suffixes:
        sections |= MARKDOWN_SECTIONS
    if any(path in {"pyproject.toml", "uv.lock"} for path in paths):
        sections.add("advisories")
    if suffixes & FRONTEND_SUFFIXES:
        sections.update({"front-end wiring", "typescript", "formatting"})
    if "tsconfig.json" in paths:
        sections.add("typescript")
    if any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in paths):
        sections.add("dead code")
    if suffixes & {".yaml", ".yml"}:
        sections.add("yaml style")
        sections.add("prose economy")
    if suffixes & {".bat", ".sh"}:
        sections.update({"unslop", "technical writing"})
    sections |= _test_coupling_sections(paths, suffixes)
    if any(is_workflow_json(path) for path in paths) or suffixes & {
        ".jinja",
        ".bat",
        ".sh",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".js",
        ".cjs",
        ".ts",
        ".txt",
        ".kcpps",
    }:
        sections.add("overlay access")
    return sections


def _review_logs() -> Path:
    """Where every gate run writes its section record."""
    return REVIEW.review_logs_root


def _logs(folder: Path) -> list[dict[str, Any]]:
    """Every readable gate record in the folder, oldest first by file name."""
    records = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            records.append(data)
    return records


def _green(data: dict[str, Any]) -> set[str]:
    """The sections one commit-stage record reports green."""
    if data.get("stage") != "commit":
        return set()
    return {str(item.get("section")) for item in data.get("sections", []) if item.get("status") == 0}


@dataclass(frozen=True)
class ReuseSeams:
    """Optional git readers for one reuse read."""

    changed_since_head: Callable[[], list[str]] | None = None
    git_text_or_none: Callable[..., str | None] | None = None


def _exact_match(records: list[dict[str, Any]], reader: Callable[..., str | None]) -> set[str]:
    """The single-run answer: a green commit record for this exact tree."""
    tree = (reader("rev-parse", "HEAD^{tree}") or "").strip()
    if not tree:
        return set()
    for data in reversed(records):
        if data.get("stage") == "commit" and data.get("tree") == tree:
            return _green(data) - NEVER_REUSED
    return set()


def _latest_green(records: list[dict[str, Any]], tree: str) -> set[str]:
    """The green sections of the newest commit record for one commit's tree.

    The tree is the content identity: an amend can change the staged path set while recording the
    same tree, and a green verdict still belongs to that content.
    """
    for data in reversed(records):
        if data.get("stage") == "commit" and data.get("tree") == tree:
            return _green(data)
    return set()


def retry_sections(changed: list[str], folder: Path | None = None, *, seams: ReuseSeams | None = None) -> set[str]:
    """Green commit-stage sections reusable when a commit is retried with the same staged paths.

    An identical staged tree reuses every green section. A changed tree reuses only sections whose
    inputs the diff between attempts did not touch, matching the composition rule used at push.
    """
    active = ReuseSeams() if seams is None else seams
    reader = file_sets.git_text_or_none if active.git_text_or_none is None else active.git_text_or_none
    current = (reader("write-tree") or "").strip()
    if not current:
        return set()
    records = _logs(folder or _review_logs())
    wanted = sorted(set(changed))
    previous = None
    for data in reversed(records):
        if data.get("stage") != "commit":
            continue
        if data.get("tree") == current:
            return _green(data) - NEVER_REUSED
        if previous is None and sorted(str(path) for path in data.get("changed") or []) == wanted:
            previous = data
    if previous is None:
        return set()
    previous_tree = str(previous.get("tree") or "")
    if not previous_tree:
        return set()
    delta = reader("diff", "--name-only", previous_tree, current)
    if delta is None:
        return set()
    paths = [line.strip() for line in delta.splitlines() if line.strip()]
    return (_green(previous) - touched_sections(paths)) - NEVER_REUSED


def committed_sections(changed: list[str], folder: Path | None = None, *, seams: ReuseSeams | None = None) -> set[str]:
    """Sections a green commit-stage run covered and no later unpushed commit invalidated.

    Each unpushed commit contributes the sections its own record reports green, minus every section a
    later commit's paths reach. A commit with no matching record contributes nothing and still invalidates
    earlier verdicts through its paths. Nothing is reused while the tree is dirty, because then the pushed
    content is not what any commit run saw.
    """
    active = ReuseSeams() if seams is None else seams
    status = file_sets.changed_since_head if active.changed_since_head is None else active.changed_since_head
    reader = file_sets.git_text_or_none if active.git_text_or_none is None else active.git_text_or_none
    try:
        if status():
            return set()
    except file_sets.GitError:
        return set()
    records = _logs(folder or _review_logs())
    commits = file_sets.unpushed_commits(read_text=reader)
    if not commits:
        return _exact_match(records, reader)
    per_commit = [file_sets.commit_paths(sha, read_text=reader) for sha in commits]
    reused: set[str] = set()
    for index, sha in enumerate(commits):
        green = _latest_green(records, file_sets.commit_tree(sha, read_text=reader))
        if not green:
            continue
        later = [path for paths in per_commit[index + 1 :] for path in paths]
        if later:
            green -= touched_sections(later)
        reused |= green
    return reused - NEVER_REUSED


def periodic_changes(read_last_full: Callable[[], str | None]) -> list[str] | None:
    """Paths changed since the last full run, or None when no baseline is recorded."""
    baseline = read_last_full()
    if not baseline:
        return None
    try:
        return file_sets.changed_since_commit(baseline)
    except file_sets.GitError:
        return None


def run_fast_periodic(argv: list[str] | None, run_full: Callable[..., int], fast_due: Callable[[], bool]) -> int:
    """Run the fast periodic sections when due. Returns a failing status, or 0 to continue."""
    if not fast_due():
        return 0
    print(f"[INFO] Fast periodic sections due: {', '.join(FAST_PERIODIC_SECTIONS)}", flush=True)
    result = run_full(argv, pushing=True, changed=None, only_sections=FAST_PERIODIC_SECTIONS)
    if not result:
        push_schedule.complete_fast_run()
    return result
