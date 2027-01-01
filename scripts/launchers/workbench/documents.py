"""Maintained Markdown and YAML inventory plus source preview for the Workbench docs review."""

from collections import Counter
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.launchers.workbench import document_eval
from scripts.shared import file_sets
from scripts.shared.document_roles import CATEGORY_DEFS, document_category, document_role


def _markdown_files(base_dir: Path | None = None) -> list[Path]:
    """Every maintained Markdown file, sorted by its repository path."""
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    files = {path for path in file_sets.maintained_files(base_dir=base) if path.suffix.lower() == ".md"}
    harness = base / "harness"
    if harness.is_dir():
        files.update(file_sets.files_under(harness, {".md"}))
    return sorted(files, key=lambda path: path.relative_to(base).as_posix())


def _yaml_files(base_dir: Path | None = None) -> list[Path]:
    """Tracked YAML files under the maintained roots and root config folders."""
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    suffixes = {".yaml", ".yml"}
    files = {path for path in base.iterdir() if path.is_file() and path.suffix.lower() in suffixes}
    qmd = base / ".qmd"
    if qmd.is_dir():
        files.update(file_sets.files_under(qmd, suffixes))
    for name in ("scripts", "harness", "bat", "notes", ".agents"):
        root = base / name
        if root.is_dir():
            files.update(file_sets.files_under(root, suffixes))
    return sorted(files, key=lambda path: path.relative_to(base).as_posix())


def _document_title(relative: str) -> str:
    """Folder and filename, the shortest label that still names the document's context."""
    parts = relative.split("/")
    return "/".join(parts[-2:]) if len(parts) > 1 else parts[0]


def _reader(path: Path) -> str:
    """The preview reader for one file type: Markdown or YAML."""
    return "yaml" if path.suffix.lower() in {".yaml", ".yml"} else "markdown"


def rows(*, base_dir: Path | None = None) -> dict[str, object]:
    """Document rows plus totals and role counts for the review view."""
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    documents: list[document_eval.DocumentRow] = []
    roles: Counter[str] = Counter()
    report_files = sorted(
        set(_markdown_files(base)) | set(_yaml_files(base)), key=lambda path: path.relative_to(base).as_posix()
    )
    for path in report_files:
        if not path.is_file():
            continue
        text = file_sets.read_text(path, encoding="utf-8-sig", errors="replace")
        relative = path.relative_to(base).as_posix()
        if path.suffix.lower() in {".yaml", ".yml"}:
            role = "yaml"
            category = "yaml"
        else:
            role = document_role(relative) or "unclassified"
            category = document_category(relative, text)
        roles[role] += 1
        documents.append(
            {
                "path": relative,
                "folder": relative.rsplit("/", 1)[0] if "/" in relative else "",
                "title": _document_title(relative),
                "reader": _reader(path),
                "role": role,
                "category": category,
                "lines": len(text.splitlines()),
                "words": len(text.split()),
                "text": text,
                "inbound_links": 0,
                "action": "",
                "action_label": "",
                "reason": "",
            }
        )
    categories = Counter(row["category"] for row in documents)
    evaluation = document_eval.evaluate(documents, base)
    return {
        "documents": documents,
        "categories": [
            {
                "id": category,
                "label": label,
                "count": len(documents) if category == "all" else categories.get(category, 0),
            }
            for category, label in CATEGORY_DEFS
        ],
        "evaluation": evaluation,
        "summary": {
            "total": len(documents),
            "lines": sum(row["lines"] for row in documents),
            "words": sum(row["words"] for row in documents),
            "roles": dict(sorted(roles.items())),
        },
    }
