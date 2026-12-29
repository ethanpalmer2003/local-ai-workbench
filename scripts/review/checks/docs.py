"""Check maintained Markdown: placement, roles, budgets, links, model and retired-name policy."""

import argparse
import importlib.util
import re
import subprocess
from collections import Counter
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.review.checks.docs_duplicates import duplicate_sentence_issues
from scripts.review.checks.docs_tables import (
    GENERATED_NAME,
    HEADING_LINE,
    UNCAPPED,
    document_role,
    section_issues,
    table_issues,
)
from scripts.review.checks.prose import list_runs
from scripts.review.core.reuse import MAX_REPORTED
from scripts.review.tools.docs_report import prose_words, skill_frontmatter_issues
from scripts.shared import file_sets
from scripts.shared.document_roles import GENERATED_HEADER
from scripts.shared.file_sets import maintained_files
from scripts.shared.io.paths import display_path
from scripts.shared.section_output import emit_capped, save_findings
from scripts.shared.tables import render_table

WORD_TIERS = {"long": 1400, "large": 1000, "medium": 700}
NEAR_CAP_PERCENT = 90
ENTRY_WORD_LIMIT = 30
LIST_ENTRY = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
ROLE_TIERS = {
    "hub": "large",
    "agent rule": "medium",
    "running list": "long",
    "generated page": "long",
    "note": "medium",
    "review record": "medium",
    "component guide": "medium",
}
MARKDOWN_NAME_ALLOWED = frozenset({"README.md", "AGENTS.md", "SKILL.md"})
ROOT_MARKDOWN_ALLOWED = frozenset({"README.md", "AGENTS.md"})
MODEL_NAME_ALLOWED = (
    "scripts/config/models/",
    "scripts/config/sdcpp/QUANTIZED.md",
    "notes/REVIEWS.md",
    "scripts/tests/notes/",
)
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


@cache
def _tracked_paths() -> frozenset[str]:
    """Every path git tracks, so a link that would vanish in a clone is told from one that survives."""
    result = subprocess.run(
        ["git", "-C", str(project_cfg.BASE_DIR), "ls-files", "-z"], capture_output=True, text=True, check=False
    )
    return frozenset(item for item in result.stdout.split("\0") if item)


def _tracked_target(destination: Path) -> bool:
    """Whether a link target survives a clone: a tracked file, or a folder holding tracked files."""
    try:
        relative = destination.resolve().relative_to(project_cfg.BASE_DIR).as_posix()
    except ValueError:
        return False
    tracked = _tracked_paths()
    if destination.is_dir():
        prefix = relative.rstrip("/") + "/"
        return any(item.startswith(prefix) for item in tracked)
    return relative in tracked


UNTRACKED_PARTS = frozenset({"output", "old", "retired", "trash"})
RUNNING_LISTS = frozenset({"TODO.md", "OPEN-QUESTIONS-RESOLVED.md", "UPSTREAM-INDEX.md", "RETIRED.md"})
POLICY_NUMBERS = (
    (
        r"\b(?:700|1000|1400)\s+words\b|\b(?:large|medium|long),\s*(?:700|1000|1400)\b",
        "word caps",
        ".agents/rules/NOTES-CONVENTIONS.md",
    ),
    (r"[Mm]cCabe[^.\n]{0,20}\b10\b", "McCabe limit", ".agents/rules/CODE.md"),
)


def _line_at(text: str, offset: int) -> int:
    """One-based line number holding a character offset."""
    return text.count("\n", 0, offset) + 1


def _policy_number_issues(relative: str, text: str) -> list[str]:
    """A policy number lives in one owning document. Anything else states it again."""
    issues = []
    for pattern, name, owner in POLICY_NUMBERS:
        match = re.search(pattern, text)
        if match and relative != owner:
            place = f"{relative}:{_line_at(text, match.start())}"
            issues.append(f"{place}: restates the {name}; that number is owned by {owner}")
    return issues


def _cached_text(path: Path) -> str:
    """A Markdown file's text, BOM stripped, read once per gate run."""
    return file_sets.read_text(path, encoding="utf-8-sig", errors="replace")


def _cap_table_issues() -> list[str]:
    """The caps the docs state must match the tiers the gate uses."""
    owner = ".agents/rules/NOTES-CONVENTIONS.md"
    rules = _cached_text(project_cfg.AGENTS_RULES_DIR / "NOTES-CONVENTIONS.md")
    stated = {tier: int(number) for tier, number in re.findall(r"\|\s*(long|large|medium|small),\s*(\d+)\s*\|", rules)}
    issues = []
    for tier in WORD_TIERS:
        if tier not in stated:
            issues.append(f"{owner}: NOTES-CONVENTIONS does not state the {tier} cap")
        elif stated[tier] != WORD_TIERS[tier]:
            match = re.search(rf"\|\s*{tier},\s*{stated[tier]}\b", rules)
            place = f"{owner}:{_line_at(rules, match.start())}" if match else owner
            message = f"NOTES-CONVENTIONS states {tier} {stated[tier]} words but the gate uses {WORD_TIERS[tier]}"
            issues.append(f"{place}: {message}")
    return issues


def _markdown_budget(relative: str) -> int | None:
    """One of three caps by role, or None for a list, which is deliberately uncapped."""
    if relative in UNCAPPED or document_role(relative) == "running list":
        return None
    return WORD_TIERS[ROLE_TIERS.get(document_role(relative) or "", "medium")]


def _markdown_name_issues(path: Path) -> list[str]:
    """Markdown basenames are uppercase, so a document is recognizable across the workspace."""
    if path.name in MARKDOWN_NAME_ALLOWED or path.stem == path.stem.upper():
        return []
    return [f"{path.relative_to(project_cfg.BASE_DIR).as_posix()}: Markdown basename must be uppercase"]


def _root_document_issues() -> list[str]:
    """The root is navigation only. Guides and running lists belong under notes/."""
    issues = []
    for path in sorted(project_cfg.BASE_DIR.glob("*.md")):
        if path.name not in ROOT_MARKDOWN_ALLOWED:
            relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
            issues.append(f"{relative}: move root documents to notes/; only README.md and AGENTS.md stay here")
    return issues


def _component_folder(path: Path) -> bool:
    return any(path.as_posix().endswith("/" + key) for key in project_cfg.COMPONENTS)


def _role_placement_issues(path: Path, relative: str) -> list[str]:
    if path.name in RUNNING_LISTS and path.parent != project_cfg.BASE_DIR / "notes":
        return [f"{relative}: running lists live at the notes root, not beside a component"]
    if path.name == "TUNING.md" and not _component_folder(path.parent):
        return [f"{relative}: TUNING.md belongs in a component folder"]
    return []


def _role_issues(files: list[Path]) -> list[str]:
    """Every maintained document must claim a role, and its role must allow that home."""
    issues: list[str] = []
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        issues.extend(_role_placement_issues(path, relative))
        if document_role(relative) is None:
            issues.append(f"{relative}: no document role; add the kind to ROLE_RULES or move the document")
    return issues


def _print_role_counts(files: list[Path]) -> int:
    """How many maintained documents each role holds, unclassified last."""
    counts = Counter(
        document_role(path.relative_to(project_cfg.BASE_DIR).as_posix()) or "unclassified"
        for path in files
        if path.suffix == ".md"
    )
    for role, count in counts.most_common():
        print(f"[INFO] {count:4d}  {role}")
    return int("unclassified" in counts)


def _word_rows(files: list[Path]) -> list[tuple[int, int, str, bool]]:
    rows = []
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        budget = _markdown_budget(relative)
        words = prose_words(_cached_text(path))
        rows.append((words, budget or 0, relative, budget is not None and words > budget))
    return sorted(rows, reverse=True)


def _print_word_counts(files: list[Path]) -> int:
    """The over-budget documents, longest first."""
    rows = _word_rows(files)
    over = sum(1 for *_, exceeded in rows if exceeded)
    if rows:
        print(
            render_table(
                [
                    [
                        str(words),
                        str(budget),
                        "over" if exceeded else "near" if _near_cap(words, budget or None) else "",
                        relative,
                    ]
                    for words, budget, relative, exceeded in rows
                ],
                ("words", "budget", "mark", "document"),
            )
        )
    print(f"[INFO] {len(rows)} documents, {over} over budget")
    return int(bool(over))


def _near_cap_documents(files: list[Path]) -> list[tuple[int, int, str]]:
    """Capped documents at or above the near-cap fraction, largest first."""
    near: list[tuple[int, int, str]] = []
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        budget = _markdown_budget(relative)
        if budget is None:
            continue
        words = prose_words(_cached_text(path))
        if _near_cap(words, budget):
            near.append((words, budget, relative))
    return sorted(near, reverse=True)


def _near_cap(words: int, budget: int | None) -> bool:
    """Whether a capped document sits at or above the near-cap fraction."""
    return bool(budget) and words <= budget and words * 100 >= budget * NEAR_CAP_PERCENT


def _entry_line_issues(relative: str, number: int, line: str) -> list[str]:
    """Word-cap findings for one table row or list entry line."""
    if line.startswith("|"):
        if set(line) <= set("|-: "):
            return []
        found: list[str] = []
        for cell in line.strip("|").split("|"):
            count = prose_words(cell)
            if count > ENTRY_WORD_LIMIT:
                found.append(f"{relative}:{number}: table cell has {count} words, limit {ENTRY_WORD_LIMIT}")
        return found
    match = LIST_ENTRY.match(line)
    if match is None:
        return []
    count = prose_words(match.group(1))
    if count <= ENTRY_WORD_LIMIT:
        return []
    return [f"{relative}:{number}: entry has {count} words, limit {ENTRY_WORD_LIMIT}"]


def _entry_issues(relative: str, text: str) -> list[str]:
    """Long table cells and list entries in uncapped lists and registers."""
    if _markdown_budget(relative) is not None:
        return []
    issues: list[str] = []
    fence = False
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            fence = not fence
            continue
        if not fence and stripped:
            issues.extend(_entry_line_issues(relative, number, stripped))
    return issues


def _pointer_stats(files: list[Path], *, tracked: Callable[[Path], bool] | None = None) -> dict[str, Any]:
    """Markdown pointers by source and target, with duplicates, self links, anchors and untracked targets."""
    check = _tracked_target if tracked is None else tracked
    sources: Counter[str] = Counter()
    targets: Counter[str] = Counter()
    pairs: Counter[tuple[str, str]] = Counter()
    self_links = anchors = external = other = 0
    untracked: set[str] = set()
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        for match in MARKDOWN_LINK.finditer(_cached_text(path)):
            raw = match.group(1).strip("<>").split(" ")[0]
            target, _, _anchor = unquote(raw).partition("#")
            if not target:
                anchors += 1
                continue
            if re.match(r"^[a-z]+:", target, re.I):
                external += 1
                continue
            if not target.endswith(".md"):
                other += 1
                continue
            destination = (path.parent / target).resolve()
            if destination == path.resolve():
                self_links += 1
                continue
            key = (
                destination.relative_to(project_cfg.BASE_DIR).as_posix()
                if destination.is_relative_to(project_cfg.BASE_DIR)
                else str(destination)
            )
            if UNTRACKED_PARTS & set(Path(target).parts) or (destination.exists() and not check(destination)):
                untracked.add(key)
            sources[relative] += 1
            targets[key] += 1
            pairs[(relative, key)] += 1
    maintained = {path.relative_to(project_cfg.BASE_DIR).as_posix() for path in files if path.suffix == ".md"}
    return {
        "sources": sources,
        "targets": targets,
        "duplicates": sorted((pair for pair, count in pairs.items() if count > 1), key=lambda pair: pair),
        "external": external,
        "other": other,
        "self_links": self_links,
        "anchors": anchors,
        "untracked": sorted(untracked),
        "unlinked": sorted(maintained - set(targets)),
    }


@cache
def _markdown_anchors(path: Path) -> set[str]:
    anchors = set()
    fenced = False
    for line in _cached_text(path).splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("#"):
            title = line.lstrip("#").strip().lower()
            anchors.add(re.sub(r"[^\w\s-]", "", title).replace(" ", "-"))
    return anchors


def _markdown_hygiene(relative: str, text: str) -> list[str]:
    """Whitespace and fence drift a formatter would otherwise own."""
    issues = []
    if not text.endswith("\n"):
        issues.append(f"{relative}:{len(text.splitlines()) or 1}: no final newline")
    tab_at = text.find("\t")
    if tab_at >= 0:
        issues.append(f"{relative}:{_line_at(text, tab_at)}: tab characters; markdown uses spaces")
    if text.count("```") % 2:
        issues.append(f"{relative}:{_line_at(text, text.rfind('```'))}: unclosed code fence")
    previous = 0
    for number, line in enumerate(text.splitlines(), 1):
        if line.rstrip() != line:
            issues.append(f"{relative}:{number}: trailing whitespace")
            break
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^(#{1,6})\s", line)
        if not match:
            continue
        level = len(match.group(1))
        if previous and level > previous + 1:
            issues.append(f"{relative}:{number}: heading level jumps from {previous} to {level}")
            break
        previous = level
    return issues


def _print_pointer_counts(files: list[Path]) -> int:
    """Markdown pointers, the most-linked documents and the ones nothing points at."""
    stats = _pointer_stats(files)
    targets: Counter[str] = stats["targets"]
    print(
        f"[INFO] {sum(targets.values())} Markdown pointers from {len(stats['sources'])} documents to {len(targets)} targets"
    )
    print(f"[INFO] {stats['external']} external links; {stats['other']} links to other files")
    print(
        f"[INFO] {stats['self_links']} self links; {stats['anchors']} same-document anchors; "
        f"{len(stats['duplicates'])} documents link one target more than once"
    )
    if stats["duplicates"]:
        print(render_table([list(pair) for pair in stats["duplicates"]], ("source", "target")))
    untracked: list[str] = stats["untracked"]
    print(f"[INFO] {len(untracked)} untracked target(s) linked (absent from a clone):")
    if untracked:
        print(render_table([[name] for name in untracked], ("untracked",)))
    print("\n[INFO] most linked:")
    for name, count in targets.most_common(10):
        print(f"[INFO] {count:5}  {name}")
    unlinked: list[str] = stats["unlinked"]
    print(f"\n{len(unlinked)} document(s) no other document points at:")
    if unlinked:
        print(render_table([[name] for name in unlinked], ("unlinked",)))
    return 0


def _link_problem(relative: str, number: int, raw: str, target: str) -> str | None:
    """Why a link target is unusable, or None when target checks can proceed."""
    place = f"{relative}:{number}"
    if UNTRACKED_PARTS & set(target.split("/")):
        return f"{place}: link into an untracked path {target}; cite the run without a link"
    if re.match(r"^[a-z]+:", target, re.I):
        return f"{place}: unsupported link scheme {target}"
    if re.match(r"^[A-Za-z]:|^/", target):
        return f"{place}: absolute link {target}; links must be relative"
    if "\\" in target:
        return f"{place}: backslash in link {target}; use forward slashes"
    if " " in raw and not raw.startswith("<"):
        return f"{place}: link with a space {target}; wrap the target in angle brackets"
    return None


def _link_issues(path: Path, relative: str, text: str, *, tracked: Callable[[Path], bool] | None = None) -> list[str]:
    check = _tracked_target if tracked is None else tracked
    issues = []
    for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
        raw = match.group(1).strip()
        target, _, anchor = unquote(raw.strip("<>")).partition("#")
        if re.match(r"^https?://|^mailto:", target, re.I):
            continue
        number = _line_at(text, match.start())
        problem = _link_problem(relative, number, raw, target)
        if problem is not None:
            issues.append(problem)
            continue
        destination = path.parent / target if target else path
        if not destination.exists():
            issues.append(f"{relative}:{number}: missing link {target}")
        elif UNTRACKED_PARTS & set(target.split("/")):
            issues.append(f"{relative}:{number}: link into an untracked path {target}; cite the run without a link")
        elif not check(destination):
            issues.append(f"{relative}:{number}: link into an untracked path {target}; cite it as plain text")
        elif anchor and destination.suffix == ".md" and anchor not in _markdown_anchors(destination):
            issues.append(f"{relative}:{number}: missing heading {target}#{anchor}")
    return issues


def _batch_reference_issues(relative: str, text: str) -> list[str]:
    issues = []
    for match in re.finditer(r"(?i)(?:C:[/\\]AI[/\\])?(bat[/\\][^`\"\r\n]*?\.bat)", text):
        target = match.group(1).replace("\\", "/")
        if any(char in target for char in "<>*{}"):
            continue
        if not (project_cfg.BASE_DIR / target).is_file():
            issues.append(f"{relative}:{_line_at(text, match.start())}: missing batch entry {target}")
    return issues


def _module_reference_issues(relative: str, text: str) -> list[str]:
    """A documented `python -m scripts.<module>` must name a module that exists."""
    issues = []
    for match in re.finditer(r"python -m (scripts(?:\.[A-Za-z_0-9]+)+)", text):
        module = match.group(1)
        target = project_cfg.BASE_DIR / module.replace(".", "/")
        if not target.with_suffix(".py").is_file() and not target.is_dir():
            issues.append(f"{relative}:{_line_at(text, match.start())}: names a missing module {module}")
    return issues


CODE_SPAN = re.compile(r"`([^`\n]+)`")
REPO_PATH = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+$")
PATH_SUFFIXES = (
    ".py",
    ".md",
    ".json",
    ".jsonc",
    ".yaml",
    ".yml",
    ".ps1",
    ".bat",
    ".ini",
    ".toml",
    ".ts",
    ".js",
    ".mjs",
    ".cjs",
    ".css",
    ".html",
    ".sh",
    ".txt",
)
UNTRACKED_ROOTS = frozenset({"data", "frameworks", "trash", "runs", "state", ".venv"})


def _path_span_issues(relative: str, text: str) -> list[str]:
    """A repo path written as inline code must exist, so a citation cannot drift from the tree.

    examples name placeholders or a pattern, not one file. A drive and a URL are not repo paths
    a document may write a path from the repository root or from its own folder. Both owners are checked
    """
    issues = []
    document_dir = (project_cfg.BASE_DIR / relative).parent
    roots = [project_cfg.BASE_DIR] if document_dir == project_cfg.BASE_DIR else [project_cfg.BASE_DIR, document_dir]
    for span_match in CODE_SPAN.finditer(text):
        span = span_match.group(1)
        token = span.strip()
        if not token.lower().endswith(PATH_SUFFIXES) or not REPO_PATH.match(token):
            continue
        first = token.split("/", 1)[0]
        if any(char in token for char in "<>*{}|") or token.startswith(("~", ".", "-")):
            continue
        if first in UNTRACKED_ROOTS:
            continue
        for root in roots:
            if (root / token).exists():
                break
            if (root / first).is_dir():
                place = f"{relative}:{_line_at(text, span_match.start(1))}"
                issues.append(f"{place}: inline code names a missing path {token}")
                break
    return issues


ROOT_NAVIGATION_TARGETS = frozenset({"notes/ONBOARDING.md", "notes/TODO.md"})
AREA_HUB = re.compile(r"(?:scripts|bat|harness)/README\.md")


def _root_navigation_issues(relative: str, text: str) -> list[str]:
    """Area hubs leave root onboarding and queue links to the root README."""
    if not AREA_HUB.fullmatch(relative):
        return []
    issues = []
    for match in MARKDOWN_LINK.finditer(text):
        target = unquote(match.group(1).strip("<>")).partition("#")[0]
        resolved = ((project_cfg.BASE_DIR / relative).parent / target).resolve()
        if resolved.is_relative_to(project_cfg.BASE_DIR):
            key = resolved.relative_to(project_cfg.BASE_DIR).as_posix()
            if key in ROOT_NAVIGATION_TARGETS:
                issues.append(f"{relative}:{_line_at(text, match.start())}: links {key}; root README owns it")
    return issues


FAILURE_REGISTER = ".agents/skills/custom/failure-modes/SKILL.md"
INTERNAL_LINK = re.compile(r"\]\(([^)#]+)\)")


@cache
def _guard_test_text() -> str:
    """Test source text that must refer to a guarded Python or JavaScript file by stem."""
    roots = (project_cfg.TESTS_DIR, project_cfg.HARNESS_DIR / "policies")
    texts = []
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.suffix in {".py", ".cjs", ".js", ".mjs"} and path.is_file():
                texts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(texts)


def _guard_reference_issues() -> list[str]:
    """Every `Guarded` row must link an existing guard that has a test reference.

    The section exists so the unguarded rows can be worked down. A row that moves up names a guard a
    reader can open, so an internal link is required and is checked here rather than trusted. A code
    guard also needs its stem in a test so a stale table row cannot claim an untested guard.
    """
    path = project_cfg.BASE_DIR / FAILURE_REGISTER
    if not path.is_file():
        return [f"{FAILURE_REGISTER}: missing"]
    guarded = False
    issues: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if line.startswith("## "):
            guarded = line[3:].strip() == "Guarded"
            continue
        if not guarded or not line.startswith("|") or set(line.strip()) <= {"|", "-", " "}:
            continue
        if line.strip().strip("|").split("|")[0].strip() == "Symptom":
            continue
        target = INTERNAL_LINK.search(line)
        if target is None:
            issues.append(f"{FAILURE_REGISTER}:{number}: a guarded row links no guard file: {line[2:60].strip()}")
            continue
        guard = (path.parent / target.group(1)).resolve()
        if not guard.is_file():
            issues.append(f"{FAILURE_REGISTER}:{number}: links {target.group(1)}, which does not exist")
        elif guard.suffix in {".py", ".js"} and guard.stem not in _guard_test_text():
            issues.append(f"{FAILURE_REGISTER}:{number}: links {target.group(1)}, which has no test reference")
    return issues


def _markdown_issues(path: Path, text: str, *, tracked: Callable[[Path], bool] | None = None) -> list[str]:
    issues = []
    relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
    budget = _markdown_budget(relative)
    words = prose_words(text)
    if budget is not None and words > budget:
        issues.append(f"{relative}: {words} words exceeds {budget}; keep procedures in one owner guide")
    issues.extend(_markdown_hygiene(relative, text))
    issues.extend(skill_frontmatter_issues(relative, text))
    issues.extend(_link_issues(path, relative, text, tracked=tracked))
    issues.extend(_batch_reference_issues(relative, text))
    issues.extend(_module_reference_issues(relative, text))
    issues.extend(_path_span_issues(relative, text))
    issues.extend(_root_navigation_issues(relative, text))
    issues.extend(_policy_number_issues(relative, text))
    issues.extend(list_runs.issues(relative, text))
    issues.extend(_generated_page_issues(relative, text))
    issues.extend(table_issues(relative, text))
    issues.extend(section_issues(relative, text))
    issues.extend(_entry_issues(relative, text))
    if document_role(relative) == "running list":
        issues.extend(_running_list_issues(relative, text))
    return issues


ENTRY_LINE = re.compile(r"^\s*(?:- \[[ xX]\]|[-*+] |\d+\. |\|)")
MAX_RUNNING_LIST_DEPTH = {"notes/TODO.md": 2}
TODO_SECTIONS = frozenset({"Measure engines and models", "Watch for releases", "Work on my own code"})


def _running_list_issues(relative: str, text: str) -> list[str]:
    """A running list's headings describe a section that carries entries, once.

    An empty section and a heading that belongs to another list are how a regroup script pasting
    entry blocks corrupts the shape: the text still parses, so only a structural rule sees it.
    """
    lines = text.splitlines()
    headings: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = HEADING_LINE.match(line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2)))
    issues: list[str] = []
    seen: set[str] = set()
    limit = MAX_RUNNING_LIST_DEPTH.get(relative, 6)
    requires_entries = relative == "notes/TODO.md"
    for position, (index, depth, title) in enumerate(headings):
        if depth > limit:
            issues.append(f"{relative}:{index + 1}: {title}: heading deeper than {limit}")
        if requires_entries and depth == 2 and title not in TODO_SECTIONS:
            issues.append(f"{relative}:{index + 1}: {title}: unknown TODO section")
        if title in seen:
            issues.append(f"{relative}:{index + 1}: {title}: repeated heading")
        seen.add(title)
        if not requires_entries:
            continue
        end = next(
            (following for following, following_depth, _title in headings[position + 1 :] if following_depth <= depth),
            len(lines),
        )
        if not any(ENTRY_LINE.match(line) for line in lines[index + 1 : end]):
            issues.append(f"{relative}:{index + 1}: {title}: heading has no entries under it")
    return issues


def _generated_page_issues(relative: str, text: str) -> list[str]:
    """A page a tool writes is named GENERATED- and its header names the command, so a reader edits neither."""
    issues = []
    named = bool(GENERATED_NAME.search(relative))
    header = GENERATED_HEADER.search(text)
    if named and header is None:
        issues.append(f"{relative}: name the command: 'Generated by `python -m <module>`; do not edit by hand.'")
    if header is not None and not named:
        place = f"{relative}:{_line_at(text, header.start())}"
        issues.append(f"{place}: generated by {header.group(1)}; rename it GENERATED-<NAME>.md")
    if header is not None and not _importable(header.group(1)):
        place = f"{relative}:{_line_at(text, header.start())}"
        issues.append(f"{place}: {header.group(1)} is not an importable module")
    return issues


def _importable(module: str) -> bool:
    """Whether the command a generated page names exists. A missing parent package raises, not returns."""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, AttributeError, ValueError):
        return False


RETIRED_LOG = project_cfg.NOTES_DIR / "RETIRED.md"


def _retired_entries() -> list[tuple[str, tuple[str, ...]]]:
    """The retired names and explicit aliases listed in the retirement log."""
    if not RETIRED_LOG.is_file():
        return []
    entries: list[tuple[str, tuple[str, ...]]] = []
    for line in RETIRED_LOG.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 4:
            continue
        name, aliases_cell, _date, _reason = cells
        if not name or name.lower() == "retired" or set(name) <= {"-", ":"}:
            continue
        entries.append((name, tuple(re.findall(r"`([^`]+)`", aliases_cell))))
    return entries


def _retired_terms() -> list[tuple[str, re.Pattern[str]]]:
    """One compiled matcher per retired entry, covering its name and written aliases."""
    terms = []
    for name, aliases in _retired_entries():
        alternatives = []
        for term in (name, *aliases):
            alternatives.append(re.escape(term).replace(r"\ ", r"\s+"))
        pattern = re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(alternatives) + r")(?![A-Za-z0-9_])", re.IGNORECASE)
        terms.append((name, pattern))
    return terms


def _retired_name_issues(files: list[Path]) -> list[str]:
    """Retired entries belong only in the retirement log, with their reason."""
    issues = []
    for path in files:
        if path.suffix != ".md" or path.resolve() == RETIRED_LOG.resolve():
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        text = _cached_text(path)
        for name, pattern in _retired_terms():
            match = pattern.search(text)
            if match:
                place = f"{relative}:{_line_at(text, match.start())}"
                issues.append(f"{place}: names retired entry {name}; move it to notes/RETIRED.md with the reason")
    return issues


def _model_names_skipped(relative: str) -> bool:
    """The catalog, dated evidence and native layouts may name an instance."""
    return relative.startswith(MODEL_NAME_ALLOWED)


def _model_name_issues(files: list[Path]) -> list[str]:
    """Model ids and weight filenames live in the catalog. A document names the role instead."""
    terms = [model.label for model in model_cfg.MODELS]
    terms.extend(Path(model.filename).name for model in model_cfg.MODELS if model.filename)
    named = sorted((term for term in terms if len(term) >= 6), key=len, reverse=True)
    issues = []
    for path in files:
        if path.suffix != ".md":
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        if _model_names_skipped(relative):
            continue
        text = _cached_text(path)
        found = next((term for term in named if term in text), None)
        if found:
            place = f"{relative}:{_line_at(text, text.find(found))}"
            issues.append(f"{place}: names a catalog model ({found}); name the role and link the catalog")
    return issues


def _hub_sibling_issues(files: list[Path]) -> list[str]:
    """A folder's hub names every sibling document, so a reader landing in the folder finds the rest."""
    folders: dict[Path, list[Path]] = {}
    for path in files:
        if path.suffix == ".md":
            folders.setdefault(path.parent, []).append(path)
    issues = []
    for members in folders.values():
        hubs = [path for path in members if path.name in {"README.md", "AGENTS.md"}]
        if not hubs:
            continue
        named: set[Path] = set()
        for hub in hubs:
            named |= _linked_files(hub, _cached_text(hub))
        for member in members:
            if member.name in {"README.md", "AGENTS.md"} or member.resolve() in named:
                continue
            relative = member.relative_to(project_cfg.BASE_DIR).as_posix()
            issues.append(f"{relative}: {hubs[0].name} beside it does not name it")
    return issues


def _linked_files(path: Path, text: str) -> set[Path]:
    """The files a document links, resolved, so a sibling link and a `../` link compare the same."""
    targets = set()
    for match in MARKDOWN_LINK.finditer(text):
        target = unquote(match.group(1).strip().strip("<>")).partition("#")[0]
        if target and not re.match(r"^[a-z]+:", target, re.I):
            targets.add((path.parent / target).resolve())
    return targets


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--words", action="store_true", help="list every maintained document by word count")
    parser.add_argument("--roles", action="store_true", help="list every maintained document by role")
    parser.add_argument("--links", action="store_true", help="report Markdown pointers and unlinked documents")
    args = parser.parse_args(argv)
    files = maintained_files()
    if args.words:
        return _print_word_counts(files)
    if args.roles:
        return _print_role_counts(files)
    if args.links:
        return _print_pointer_counts(files)
    issues = (
        _root_document_issues()
        + _role_issues(files)
        + _model_name_issues(files)
        + _retired_name_issues(files)
        + _cap_table_issues()
        + _guard_reference_issues()
        + _hub_sibling_issues(files)
        + duplicate_sentence_issues(files)
    )
    for path in files:
        if path.suffix != ".md":
            continue
        text = _cached_text(path)
        issues += _markdown_name_issues(path)
        issues += _markdown_issues(path, text)
    emit_capped(issues, MAX_REPORTED)
    if issues:
        duplicates = list(_pointer_stats(files)["duplicates"])
        if duplicates:
            print(render_table([list(pair) for pair in duplicates[:MAX_REPORTED]], ("source", "target")))
        if len(duplicates) > MAX_REPORTED:
            saved = save_findings([f"{source} -> {target}" for source, target in duplicates])
            print(
                f"[INFO] {len(duplicates) - MAX_REPORTED} more duplicate pointer(s) not shown; "
                f"full list of {len(duplicates)}: {display_path(saved)}"
            )
        near = _near_cap_documents(files)
        if near:
            print(f"[WARN] {len(near)} document(s) at {NEAR_CAP_PERCENT}% or more of their word cap; run --words")
    print(f"[{'FAIL' if issues else 'OK'}] Docs: {len(files)} files, {len(issues)} issues")
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
