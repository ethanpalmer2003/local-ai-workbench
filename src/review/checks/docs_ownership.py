"""Checks that hand-maintained docs point at source registries and retired pages stay gone."""

import json
import re
from functools import cache
from pathlib import Path

import yaml

from src.config import project_config as project_cfg
from src.config.shared import inference_engines
from src.review.checks.docs_tables import GENERATED_NAME
from src.shared.file_sets import maintained_files

MIN_ENGINE_TABLE_ROWS = 5
MIN_MODEL_TABLE_ROWS = 2
TableRows = list[list[str]]
RETIRED_DOCUMENTS = {
    "src/config/models/FUTURE-MODELS.md": (
        "parameter splits belong to src/config/models/future_models.yaml rendered by model_memory --future"
    ),
    "src/download/frameworks/PLATFORMS.md": (
        "status and class belong to src/config/shared/inference_engines.yaml and GENERATED-LLM-ENGINES.md"
    ),
    "src/download/frameworks/UPDATES-COMPONENTS.md": "component maintenance belongs to each component guide",
    "src/tests/notes/STATUS-INDEX.md": "validation evidence belongs to GENERATED-CAPABILITY-MATRIX.md",
}


@cache
def owned_table_rows() -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Identifiers from the registries a hand-maintained table must not copy."""
    engines = frozenset(entry.engine for entry in inference_engines.engines())
    future_payload = yaml.safe_load(project_cfg.FUTURE_MODELS_PATH.read_text(encoding="utf-8"))
    if not isinstance(future_payload, dict):
        raise ValueError("src/config/models/future_models.yaml must be a mapping")
    future_items = future_payload.get("models")
    if not isinstance(future_items, list):
        future_items = []
    future_names = frozenset(
        str(item.get(key))
        for item in future_items
        if isinstance(item, dict)
        for key in ("expected", "reference")
        if item.get(key)
    )
    catalog_path = project_cfg.MODELS_CONFIG_DIR / "catalog.json"
    catalog_payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(catalog_payload, dict):
        raise ValueError("src/config/models/catalog.json must be a JSON object")
    catalog_items = catalog_payload.get("models")
    if not isinstance(catalog_items, list):
        catalog_items = []
    labels: set[str] = set()
    for item in catalog_items:
        if isinstance(item, dict) and item.get("label"):
            label = str(item["label"])
            labels.add(label)
            labels.add(Path(label).name)
    return engines, future_names, frozenset(labels)


def _table_cell(value: str) -> str:
    return value.strip().strip("`*_ ")


def _engine_match(cell: str, engines: frozenset[str]) -> str | None:
    for name in engines:
        if cell == name or cell.startswith((name + " ", name + "(", name + ",", name + ":")):
            return name
    return None


def _unfenced_lines(text: str) -> list[str]:
    """Lines outside fenced code blocks, with fenced lines blanked so line numbers stay true."""
    lines: list[str] = []
    fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            lines.append("")
        else:
            lines.append("" if fence else line)
    return lines


def _table_separator(line: str) -> bool:
    return set(line.strip()) <= {"|", "-", ":", " "}


def _table_cells(line: str) -> list[str]:
    return [_table_cell(cell) for cell in line.strip().strip("|").split("|")]


def _table_rows(block: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in block.splitlines()[1:]:
        if not _table_separator(line):
            rows.append(_table_cells(line))
    return rows


def _table_blocks(text: str) -> list[tuple[int, TableRows]]:
    """Every Markdown table's start line and data rows, skipping headers and separators."""
    joined = "\n".join(_unfenced_lines(text))
    blocks: list[tuple[int, list[list[str]]]] = []
    for match in re.finditer(r"(?m)^\|[^\n]*(?:\n\|[^\n]*)*", joined):
        rows = _table_rows(match.group(0))
        if rows:
            blocks.append((joined.count("\n", 0, match.start()) + 1, rows))
    return blocks


def _table_registry_issues(relative: str, table_start: int, rows: list[list[str]]) -> list[str]:
    """One parsed table's copied-registry findings."""
    engines, future_names, labels = owned_table_rows()
    engine_hits = {match for row in rows if row for match in [_engine_match(row[0], engines)] if match is not None}
    future_hits = {value for row in rows for value in row if value in future_names}
    label_hits = {label for row in rows for value in row for label in labels if label == value or label in value}
    issues: list[str] = []
    if len(engine_hits) >= MIN_ENGINE_TABLE_ROWS:
        issues.append(
            f"{relative}:{table_start}: table copies {len(engine_hits)} engine rows; "
            "point to src/config/shared/inference_engines.yaml or generate the page"
        )
    if len(future_hits) >= MIN_MODEL_TABLE_ROWS:
        issues.append(
            f"{relative}:{table_start}: table copies {len(future_hits)} future-model rows; "
            "render src/config/models/future_models.yaml with model_memory --future"
        )
    if len(label_hits) >= MIN_MODEL_TABLE_ROWS:
        issues.append(
            f"{relative}:{table_start}: table copies {len(label_hits)} model catalog rows; "
            "point to src/config/models/catalog.json or generate the page"
        )
    return issues


def registry_table_issues(relative: str, text: str) -> list[str]:
    """A hand-maintained table stops copying rows owned by a registry. point to or generate it."""
    if GENERATED_NAME.search(relative):
        return []
    issues: list[str] = []
    for start, rows in _table_blocks(text):
        issues.extend(_table_registry_issues(relative, start, rows))
    return issues


def retired_document_issues(relative_paths: list[str] | None = None) -> list[str]:
    """Retired pages stay tombstoned with the owner that replaced them."""
    if relative_paths is None:
        candidates = {path.relative_to(project_cfg.BASE_DIR).as_posix() for path in maintained_files()}
    else:
        candidates = set(relative_paths)
    return [
        f"{relative}: retired page; {RETIRED_DOCUMENTS[relative]}"
        for relative in sorted(candidates & RETIRED_DOCUMENTS.keys())
    ]
