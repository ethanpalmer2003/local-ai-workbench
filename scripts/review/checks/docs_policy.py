"""Retired-name, model-name and hub-sibling document policy checks."""

import re
from pathlib import Path
from urllib.parse import unquote

from scripts.config import project_config as project_cfg
from scripts.config.models import api as model_cfg
from scripts.shared import file_sets
from scripts.shared.document_roles import document_role

MODEL_NAME_GUIDE = "QUANTIZED.md"
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def line_at(text: str, offset: int) -> int:
    """One-based line number holding a character offset."""
    return text.count("\n", 0, offset) + 1


def cached_text(path: Path) -> str:
    """A Markdown file's text, BOM stripped, read once per gate run."""
    return file_sets.read_text(path, encoding="utf-8-sig", errors="replace")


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


def retired_name_issues(files: list[Path]) -> list[str]:
    """Retired entries belong only in the retirement log, with their reason."""
    issues = []
    for path in files:
        if path.suffix != ".md" or path.resolve() == RETIRED_LOG.resolve():
            continue
        relative = path.relative_to(project_cfg.BASE_DIR).as_posix()
        text = cached_text(path)
        for name, pattern in _retired_terms():
            match = pattern.search(text)
            if match:
                place = f"{relative}:{line_at(text, match.start())}"
                issues.append(f"{place}: names retired entry {name}; move it to notes/RETIRED.md with the reason")
    return issues


def _repo_prefix(path: Path) -> str:
    return path.relative_to(project_cfg.BASE_DIR).as_posix().rstrip("/") + "/"


def _model_names_skipped(relative: str) -> bool:
    """The catalog, quantized component guides, dated evidence and review records may name an instance."""
    if document_role(relative) == "review record":
        return True
    if relative.startswith(_repo_prefix(project_cfg.MODELS_CONFIG_DIR)):
        return True
    if relative.startswith(_repo_prefix(project_cfg.TESTS_DIR / "notes")):
        return True
    return Path(relative).name == MODEL_NAME_GUIDE and relative.startswith(_repo_prefix(project_cfg.CONFIG_DIR))


def model_name_issues(files: list[Path]) -> list[str]:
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
        text = cached_text(path)
        found = next((term for term in named if term in text), None)
        if found:
            place = f"{relative}:{line_at(text, text.find(found))}"
            issues.append(f"{place}: names a catalog model ({found}); name the role and link the catalog")
    return issues


def hub_sibling_issues(files: list[Path]) -> list[str]:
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
            named |= _linked_files(hub, cached_text(hub))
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
