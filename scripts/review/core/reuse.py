"""Reuse green commit-stage gate runs at push, composing them across unpushed commits.

The commit hook stashes unstaged edits, so its run saw the index that became that commit. A section green
at one unpushed commit stays valid at the pushed tree unless a later commit touched its inputs, judged by
`touched_sections` over the later commits' paths. Sections that read only machine state are never reused:
`local state` judges this machine now, not at commit time, and push-only sections never ran at commit.

jscpd reads scripts/ in about 0.1 s, so a pasted block is caught at commit

slow or network-bound, and a few local commits of delay cannot land them in a push: a type error,
  an over-cap file, a dead definition or a new CVE is caught when the branch is pushed. A commit runs
  the sections whose findings are cheap to fix where they were made

environment sections read the installed venv, so they join the push gate, where a network check is
  already allowed. `local state` is 0.1 s and belongs on every commit. --local and --all run both sets

one bound for every check's console output, so a broken tree stays readable

judged against the machine as it stands at push time, so a verdict from commit time is never carried
"""

import json
from pathlib import Path
from typing import Any

from scripts.review.core.config import REVIEW
from scripts.shared import file_sets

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
        "timing contract",
        "option sprawl",
        "visibility",
    }
)
MARKDOWN_SECTIONS = frozenset(
    {"typography", "semicolons", "unslop", "technical writing", "spelling variants", "spelling"}
)
FRONTEND_SUFFIXES = frozenset({".js", ".css", ".html", ".cjs", ".ts"})
PUSH_ONLY_SECTIONS = frozenset({"types", "dead code"})
ENV_SECTIONS = frozenset({"inventory", "advisories", "deptry", "lock check"})
LOCAL_SECTIONS = frozenset({"local state"}) | ENV_SECTIONS
MAX_REPORTED = 40
NEVER_REUSED = frozenset({"local state"}) | PUSH_ONLY_SECTIONS | ENV_SECTIONS


def touched_sections(paths: list[str]) -> set[str]:
    """The sections whose inputs changed: a rename of batch files needs layout and docs only."""
    sections = {"layout", "docs", "platform boundaries", "single-owner tokens", "private data", "package markers"}
    suffixes = {Path(path).suffix.lower() for path in paths}
    if ".py" in suffixes:
        sections |= PYTHON_SECTIONS
    if ".md" in suffixes:
        sections |= MARKDOWN_SECTIONS
    if suffixes & FRONTEND_SUFFIXES:
        sections.update({"front-end wiring", "typescript"})
    if "tsconfig.json" in paths:
        sections.add("typescript")
    if any("config/models" in path or path.endswith("ids.py") for path in paths):
        sections.add("model references")
    if any(Path(path).suffix.lower() in {".json", ".yaml", ".yml"} for path in paths):
        sections.add("dead code")
    if suffixes & {".yaml", ".yml"}:
        sections.add("yaml style")
    if suffixes & {".bat", ".sh"}:
        sections.update({"unslop", "technical writing"})
    if any(path.startswith("scripts/config/comfyui/") and path.endswith(".json") for path in paths) or suffixes & {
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


def _exact_match(records: list[dict[str, Any]]) -> set[str]:
    """The single-run answer: a green commit record for this exact tree."""
    tree = (file_sets.git_text_or_none("rev-parse", "HEAD^{tree}") or "").strip()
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


def committed_sections(changed: list[str], folder: Path | None = None) -> set[str]:
    """Sections a green commit-stage run covered and no later unpushed commit invalidated.

    Each unpushed commit contributes the sections its own record reports green, minus every section a
    later commit's paths reach. A commit with no matching record contributes nothing and still invalidates
    earlier verdicts through its paths. Nothing is reused while the tree is dirty, because then the pushed
    content is not what any commit run saw.
    """
    try:
        if file_sets.changed_since_head():
            return set()
    except file_sets.GitError:
        return set()
    records = _logs(folder or _review_logs())
    commits = file_sets.unpushed_commits()
    if not commits:
        return _exact_match(records)
    per_commit = [file_sets.commit_paths(sha) for sha in commits]
    reused: set[str] = set()
    for index, sha in enumerate(commits):
        green = _latest_green(records, file_sets.commit_tree(sha))
        if not green:
            continue
        later = [path for paths in per_commit[index + 1 :] for path in paths]
        if later:
            green -= touched_sections(later)
        reused |= green
    return reused - NEVER_REUSED
