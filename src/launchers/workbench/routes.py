"""Workbench GET API routes and query parameter parsing."""

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs

from src.launchers.workbench import actions, nonlocal_usage, ui_metadata
from src.launchers.workbench.views import (
    code_review,
    documents,
    engine_view,
    evidence_view,
    memory_view,
    models_view,
    service_view,
    taxonomy_view,
)

QUERY_ROUTES = frozenset({"/api/log-tail", "/api/runs", "/api/output-images", "/api/output-image-info"})
API_ROUTES: dict[str, Callable[[], object]] = {
    "/api/health": lambda: {"ok": True},
    "/api/models": models_view.model_rows,
    "/api/vram-measurements": models_view.measurement_rows,
    "/api/llm-test-data": models_view.llm_test_rows,
    "/api/engines": engine_view.payload,
    "/api/other-engines": engine_view.other_payload,
    "/api/services": service_view.service_rows,
    "/api/actions": actions.snapshot,
    "/api/logs": evidence_view.log_rows,
    "/api/docs": documents.rows,
    "/api/review": code_review.rows,
    "/api/ui": ui_metadata.ui_metadata,
    "/api/taxonomy": taxonomy_view.payload,
    "/api/speech-models": actions.practice_catalog,
    "/api/speech-lifecycle": actions.practice_lifecycle,
    "/api/sub-usage": nonlocal_usage.usage,
    "/api/memory-consumers": memory_view.memory_consumers_view,
}


@dataclass(frozen=True)
class RunsQuery:
    view: str | None = None
    content: tuple[str, ...] = ()
    media: tuple[str, ...] = ()


def _csv_parameter(values: dict[str, list[str]], name: str) -> tuple[str, ...]:
    raw = values.get(name, [])
    return tuple(part for chunk in raw for part in chunk.split(",") if part)


def runs_query(query: str) -> RunsQuery:
    values = parse_qs(query)
    return RunsQuery(
        view=values.get("view", [None])[0],
        content=_csv_parameter(values, "content"),
        media=_csv_parameter(values, "media"),
    )
