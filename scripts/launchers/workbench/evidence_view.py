"""Workbench run and log evidence read models, with backend-owned area and media labels."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import TypedDict

from scripts.config import project_config as project_cfg
from scripts.config.models.packages import MEDIA_CATEGORIES
from scripts.config.shared.framework_taxonomy import PURPOSE_TITLES
from scripts.launchers.shared.log_evidence import LogRow
from scripts.launchers.shared.log_evidence import log_rows as _log_rows
from scripts.launchers.workbench.cache import cached
from scripts.shared.io.paths import display_path

RUN_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)


MAX_RUNS = 25


class RunRow(TypedDict):
    area: str
    run_id: str
    name: str
    content_type: str
    media_types: list[str]
    media: str
    status: str
    outcome: str
    modified: float
    report: str


OK_STATUSES = {"completed", "ok", "success", "succeeded", "done"}


FAILED_STATUSES = {"failed", "error", "errored"}


def _report_status(payload: dict[str, object], report: Path) -> str:
    """The recorded top-level status, else the per-result states in the same report, else plain recorded.

    Some runners write per-engine results without a top-level status. Their reports are still
    recorded evidence, so the run status derives from those states instead of claiming otherwise.
    Only a folder with no report at all is unrecorded.
    """
    recorded = str(payload.get("status") or "")
    if recorded:
        return recorded
    if not report.is_file():
        return "unrecorded"
    results = payload.get("results")
    states = (
        {str(row["status"]) for row in results if isinstance(row, dict) and row.get("status") is not None}
        if isinstance(results, list)
        else set()
    )
    if not states:
        return "recorded"
    if states <= OK_STATUSES:
        return "completed"
    if "running" in states:
        return "running"
    if states & FAILED_STATUSES and not states & OK_STATUSES:
        return "failed"
    if states & OK_STATUSES:
        return "partial"
    if states & FAILED_STATUSES:
        return "failed"
    return sorted(states)[0]


def _media_for(category: object) -> tuple[list[str], str]:
    """The workbench media view ids and taxonomy title one recorded report category names.

    The canonical media purposes come from the catalog taxonomy, so a legacy category written as
    the purpose title (such as video for videogen) still resolves through the same owner.
    """
    key = str(category or "").strip().casefold()
    if not key:
        return [], ""
    media = key if key in MEDIA_CATEGORIES else ""
    if not media:
        media = next((name for name in sorted(MEDIA_CATEGORIES) if PURPOSE_TITLES[name].casefold() == key), "")
    if not media:
        return [], ""
    view = "images" if media == "image" else media
    return [view], PURPOSE_TITLES[media]


def _run_content_type(root: Path) -> str:
    """Whether a run belongs to benchmark evidence or test evidence, from its root."""
    try:
        resolved = root.resolve()
    except OSError:
        resolved = root
    benchmark = project_cfg.BENCHMARK_OUTPUT_DIR
    try:
        if resolved == benchmark.resolve() or root.name == benchmark.name:
            return "benchmarks"
    except OSError:
        if root.name == benchmark.name:
            return "benchmarks"
    return "tests"


def _run_row(path: Path, root: Path, view: str | None = None, *, base_dir: Path | None = None) -> RunRow | None:
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    try:
        relative = path.relative_to(root)
        modified = path.stat().st_mtime
    except OSError:
        return None
    report = path / "artifacts" / "report.json"
    payload: dict[str, object] = {}
    if report.is_file():
        try:
            decoded = json.loads(report.read_text(encoding="utf-8"))
            payload = decoded if isinstance(decoded, dict) else {}
        except (OSError, ValueError):
            payload = {}
    area = (relative.parts[0] if relative.parts else path.name).replace("_", "-")
    name = str(payload.get("name") or relative.as_posix())
    media_types, media = _media_for(payload.get("category"))
    if view is not None and view not in media_types:
        return None
    return {
        "area": area,
        "run_id": path.name,
        "name": name,
        "content_type": _run_content_type(root),
        "media_types": media_types,
        "media": media,
        "status": _report_status(payload, report),
        "outcome": str(payload.get("outcome") or path.parent.name),
        "modified": modified,
        "report": display_path(report, base) if report.is_file() else "",
    }


def recent_runs(
    limit: int = MAX_RUNS,
    view: str | None = None,
    *,
    content: Sequence[str] | None = None,
    media: Sequence[str] | None = None,
    roots: Sequence[Path] | None = None,
    base_dir: Path | None = None,
) -> list[RunRow]:
    """The newest run folders under the configured evidence roots (cached 30 seconds)."""
    active_roots = RUN_ROOTS if roots is None else tuple(roots)
    content_key = tuple(content or ())
    media_key = tuple(media or ())
    key = f"runs:{limit}:{view or ''}:{content_key}:{media_key}:{active_roots}:{base_dir}"
    return cached(
        key,
        30,
        lambda: _recent_runs(limit, view, roots=active_roots, base_dir=base_dir, content=content_key, media=media_key),
    )


RUN_DISCOVERY_DEPTH = 7


def _run_candidates(current: Path, depth: int, found: list[Path]) -> None:
    """Run folders under current, in walk order, without descending into a folder that is one."""
    if depth <= 0:
        return
    try:
        entries = list(current.iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            if not entry.is_dir() or entry.is_symlink():
                continue
        except OSError:
            continue
        if entry.name.isdigit() and len(entry.name) >= 15:
            try:
                populated = any(entry.iterdir())
            except OSError:
                populated = False
            if populated:
                found.append(entry)
                continue
        _run_candidates(entry, depth - 1, found)


def _run_matches(row: RunRow, content: set[str], media: set[str]) -> bool:
    if content and row["content_type"] not in content:
        return False
    return not media or bool(media.intersection(row["media_types"]))


def _recent_runs(
    limit: int,
    view: str | None,
    roots: Sequence[Path],
    base_dir: Path | None,
    content: Sequence[str] = (),
    media: Sequence[str] = (),
) -> list[RunRow]:
    """Newest runs first: shortlist by folder time before reading any report, so older runs cost a stat, not a parse."""
    if limit <= 0:
        return []
    seen: set[Path] = set()
    candidates: list[tuple[float, Path, Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        found: list[Path] = []
        _run_candidates(root, RUN_DISCOVERY_DEPTH, found)
        for path in found:
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                modified = path.stat().st_mtime
            except OSError:
                continue
            candidates.append((modified, path, root))
    candidates.sort(key=lambda item: item[0], reverse=True)
    rows: list[RunRow] = []
    content_filter = set(content)
    media_filter = set(media)
    for _modified, path, root in candidates:
        row = _run_row(path, root, view, base_dir=base_dir)
        if row is not None and _run_matches(row, content_filter, media_filter):
            rows.append(row)
            if len(rows) >= limit:
                break
    return rows


def log_rows(*, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> list[LogRow]:
    """Recent log and generated files inside the allowlisted roots (cached 30 seconds)."""
    active_roots = tuple(roots) if roots is not None else None
    return cached(f"logs:{active_roots}:{base_dir}", 30, lambda: _log_rows(roots=active_roots, base_dir=base_dir))
