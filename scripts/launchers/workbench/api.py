"""Read-only workbench data: services, catalog models, GPU state, runs and logs.

How to load each service by hand when it is not started here. Empty means the workbench Start
button (via launch_all) is the way in because there is no dedicated batch for that service.
"""

import json
import os
import platform
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

import psutil

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as model_cfg
from scripts.config.models.packages import CPU_ONLY_MODELS, MODIFIER_PREFIXES, PACKAGES
from scripts.config.shared import contexts, memory_units
from scripts.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from scripts.launchers import launch_util
from scripts.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot
from scripts.launchers.shared.services.service_lifecycle import MODE_TITLES, MODES, SELECT_STAGES, STAGE_TITLES
from scripts.launchers.shared.services.vram_estimate import (
    gguf_cpu_moe_estimate_mb,
    model_vram_estimate_mb,
    read_measured_vram,
    read_vram_measurements,
    stage_default_framework,
)
from scripts.launchers.speech.asr import selector as asr_selector
from scripts.launchers.speech.asr.shared import stages
from scripts.launchers.workbench.endpoints import SERVICE_ENDPOINTS, ServiceEndpoint, gateway_href, service_categories
from scripts.launchers.workbench.ui_links import UI_ROUTES, ui_links
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready

LOG_ROOTS = (project_cfg.LOGS_DIR, project_cfg.GENERATED_DIR)
RUN_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
MAX_RUNS = 25
MAX_LOGS = 80
MAX_TAIL_BYTES = 64 * 1024
MAX_LOG_DEPTH = 4
IMAGE_SAMPLERS = ("euler_a", "euler", "heun", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "uni_pc", "lcm")


ListenerMap = dict[int, list[int]]
ListenerFinder = Callable[..., ListenerMap]
ReadyProbe = Callable[[tuple[str, ServiceEndpoint]], bool]


class ModelRow(TypedDict):
    id: str
    category: str
    installed: bool
    size_bytes: int | None
    estimated_vram_mb: float | None
    real_vram_mb: float | None
    measurements: list[dict[str, Any]]
    modifier: bool
    merged_from: list[str] | None
    filename: str | None
    notes: str


class ServiceRow(TypedDict):
    id: str
    category: list[str]
    port: int
    internal_port: int | None
    ready: bool
    listening: bool
    pid: int | None
    launch: str


SERVICE_BATS: dict[str, str] = {
    service_id: endpoint.launch for service_id, endpoint in SERVICE_ENDPOINTS.items() if endpoint.launch
}
BENCHMARK_BATS = (
    "bat/windows/benchmarks/benchmark_framework_compare.bat",
    "bat/windows/benchmarks/benchmark_coding_agent.bat",
)
VIEW_COMMANDS: dict[str, tuple[str, ...]] = {
    "images": (SERVICE_BATS["sdcpp"], SERVICE_BATS["comfyui"]),
    "videogen": (SERVICE_BATS["comfyui"], SERVICE_BATS["sdcpp"]),
    "benchmarks": BENCHMARK_BATS,
}
GATEWAY_LINKS: dict[str, dict[str, str]] = {
    service_id: {"label": service_id, "href": gateway_href(service_id)}
    for service_id, endpoint in SERVICE_ENDPOINTS.items()
    if endpoint.gateway
}
WORKBENCH_VIEW_GROUPS = ({"id": "main", "label": ""}, {"id": "tests", "label": "Tests"})
WORKBENCH_VIEWS = (
    {"id": "services", "label": "Services", "group": "main"},
    {"id": "harnesses", "label": "Harnesses", "group": "main"},
    {"id": "nonlocal", "label": "Non-local", "group": "main"},
    {"id": "links", "label": "Links", "group": "main"},
    {"id": "models", "label": "Models", "group": "main"},
    {"id": "evidence", "label": "Evidence", "group": "main"},
    {"id": "practice", "label": "Practice", "group": "tests"},
    {"id": "fullstacktest", "label": "Full stack test", "group": "tests"},
    {"id": "comparison", "label": "Comparison", "group": "tests"},
    {"id": "images", "label": "Images", "group": "tests"},
)
IMAGE_RUN_NAME = re.compile(r"sdcpp|comfyui", re.IGNORECASE)


class EvidenceFilterOption(TypedDict):
    id: str
    label: str
    source: str


class EvidenceFilterGroup(TypedDict):
    id: str
    label: str
    defaults: list[str]
    empty: str
    options: tuple[EvidenceFilterOption, ...]


MEASUREMENT_SECTIONS: tuple[dict[str, str], ...] = (
    {"id": "default_framework_default_model", "label": "Default frameworks, default models"},
    {"id": "default_framework_other_model", "label": "Default frameworks, non-default models"},
    {"id": "other_framework_default_model", "label": "Default models, non-default frameworks"},
    {"id": "no_defaults", "label": "No defaults"},
)


EVIDENCE_FILTERS: tuple[EvidenceFilterGroup, ...] = (
    {
        "id": "content",
        "label": "Content type",
        "defaults": ["benchmarks", "tests"],
        "empty": "none",
        "options": (
            {"id": "benchmarks", "label": "Benchmarks", "source": "runs"},
            {"id": "tests", "label": "Tests", "source": "runs"},
            {"id": "logs", "label": "Logs", "source": "logs"},
        ),
    },
    {
        "id": "media",
        "label": "Media type",
        "defaults": [],
        "empty": "all",
        "options": (
            {"id": "images", "label": "Images", "source": "runs"},
            {"id": "videogen", "label": "Videos", "source": "runs"},
        ),
    },
)
VIDEO_RUN_NAME = re.compile(r"video|ltx", re.IGNORECASE)


class RunRow(TypedDict):
    area: str
    run_id: str
    name: str
    content_type: str
    media_types: list[str]
    status: str
    outcome: str
    modified: float
    report: str


class LogRow(TypedDict):
    path: str
    modified: float


class GpuRow(TypedDict):
    used_mb: float
    total_mb: float | None
    available_mb: float | None
    process_used_mb: float | None
    adapter_id: str | None


class RamRow(TypedDict):
    total_bytes: int
    used_bytes: int
    available_bytes: int


def _ram_row() -> RamRow | None:
    """Host RAM totals and usage in bytes, for the header and offload planning."""
    try:
        memory = psutil.virtual_memory()
    except (psutil.Error, OSError):
        return None
    total = int(memory.total)
    available = int(memory.available)
    return {"total_bytes": total, "used_bytes": max(total - available, 0), "available_bytes": available}


_gpu_cache: tuple[float, GpuRow | None] = (0.0, None)


def _gpu_row() -> GpuRow | None:
    """Snapshot the GPU, reusing a fifteen-second result so a polling page cannot spawn a process per view."""
    global _gpu_cache
    now = time.monotonic()
    if now - _gpu_cache[0] < 15:
        return _gpu_cache[1]
    snapshot = get_adapter_snapshot() or get_gpu_memory_snapshot()
    row: GpuRow | None = None
    if snapshot is not None:
        row = {
            "used_mb": snapshot.used_mb,
            "total_mb": snapshot.total_mb,
            "available_mb": snapshot.available_mb,
            "process_used_mb": snapshot.process_used_mb,
            "adapter_id": snapshot.adapter_id,
        }
    _gpu_cache = (now, row)
    return row


@dataclass(frozen=True)
class StatusSeams:
    """Dashboard section providers for one status read."""

    models: Callable[[], list[ModelRow]] | None = None
    services: Callable[[], list[ServiceRow]] | None = None
    gpu: Callable[[], GpuRow | None] | None = None
    ram: Callable[[], RamRow | None] | None = None


_cache: dict[str, tuple[float, Any]] = {}


def _cached[T](key: str, ttl: float, produce: Callable[[], T]) -> T:
    """A generous server-side cache: repeat page loads coalesce instead of re-probing.

    Static facts (catalog installs, run folders, log listings) keep long lives. Volatile service
    state keeps a few seconds, which is long enough to coalesce a burst of page loads and short
    enough to stay truthful. Actions invalidate the volatile keys (see invalidate_caches).
    """
    now = time.monotonic()
    hit = _cache.get(key)
    if hit is not None and now - hit[0] < ttl:
        return hit[1]
    value = produce()
    _cache[key] = (now, value)
    return value


def invalidate_caches() -> None:
    """Drop volatile service state after a workbench action changed it. Static facts stay cached."""
    for key in ("services", "status"):
        _cache.pop(key, None)


def _measurement_model_name(model_id: str) -> str:
    return model_id.rsplit("/", 1)[-1]


def _default_model_names_for_stage(stage: str) -> set[str]:
    """Model basenames the backend treats as defaults for one measurement stage."""
    if stage == "asr":
        label = model_cfg.label_for_path(asr_selector.model(profile_cfg.DEFAULT_ASR))
        labels = [label] if label else []
    elif stage == "tts":
        labels = [profile_cfg.DEFAULT_TTS, profile_cfg.DEFAULT_MULTILINGUAL_TTS]
    elif stage == "llm":
        labels = [
            profile_cfg.DEFAULT_LLM,
            profile_cfg.DEFAULT_MULTILINGUAL_LLM,
            coding_clients.DEFAULT_CODING_AGENT_MODEL,
        ]
    elif stage == "image":
        path = Path(base_cfg.SDCPP_MODELS[str(base_cfg.SDCPP_SERVICE.model)])
        label = model_cfg.label_for_path(path)
        labels = [label] if label else []
    elif stage == "videogen":
        labels = [profile_cfg.default_videogen_model()]
    else:
        return set()
    names: set[str] = set()
    for label in labels:
        names.add(label.rsplit("/", 1)[-1])
        for package in PACKAGES:
            if label in package.members:
                names.add(package.id.rsplit("/", 1)[-1])
    return names


def _measurement_section(default_framework: bool, default_model: bool) -> str:
    if default_framework and default_model:
        return "default_framework_default_model"
    if default_framework:
        return "default_framework_other_model"
    if default_model:
        return "other_framework_default_model"
    return "no_defaults"


def measurement_rows(measurements: Sequence[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every recorded VRAM measurement with a basename-only model label and default flag."""
    source = read_vram_measurements() if measurements is None else measurements
    rows: list[dict[str, Any]] = []
    defaults_by_stage: dict[str, set[str]] = {}
    for item in source:
        row = dict(item)
        model = _measurement_model_name(str(row.get("model_id") or ""))
        row["model"] = model
        framework = str(row.get("framework") or "")
        stage = str(row.get("stage") or "")
        default = bool(framework) and framework == stage_default_framework(stage)
        if stage not in defaults_by_stage:
            defaults_by_stage[stage] = _default_model_names_for_stage(stage)
        default_model = model in defaults_by_stage[stage]
        row["default"] = default
        row["default_model"] = default_model
        row["section"] = _measurement_section(default, default_model)
        rows.append(row)
    return rows


def _measurements_by_model(
    rows: Sequence[ModelRow], measurements: Sequence[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {row["id"]: [] for row in rows}
    for item in measurements:
        model_id = str(item.get("model_id") or "")
        if model_id in grouped:
            grouped[model_id].append(item)
            continue
        base = _measurement_model_name(model_id)
        candidates = [row_id for row_id in grouped if _measurement_model_name(row_id) == base]
        if len(candidates) == 1:
            grouped[candidates[0]].append(item)
            continue
        framework = str(item.get("framework") or "")
        scoped = [row_id for row_id in candidates if f"/{framework}/" in f"/{row_id}/"]
        if len(scoped) == 1:
            grouped[scoped[0]].append(item)
    return grouped


def _latest_measurement_mb(items: Sequence[dict[str, Any]]) -> float | None:
    latest: tuple[float, str] | None = None
    for item in items:
        value = item.get("process_peak_mb")
        if value is None:
            value = item.get("load_peak_mb")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        stamp = str(item.get("updated") or "")
        if latest is None or stamp >= latest[1]:
            latest = (float(value), stamp)
    return None if latest is None else latest[0]


def model_rows(
    *,
    models: Sequence[Any] | None = None,
    packages: Sequence[Any] | None = None,
    measured_reader: Callable[[], dict[str, float]] | None = None,
    measurement_reader: Callable[[], list[dict[str, Any]]] | None = None,
) -> list[ModelRow]:
    """Every catalog entry with its local install, size and VRAM estimates (cached 5 minutes)."""
    model_entries = model_cfg.MODELS if models is None else models
    package_entries = PACKAGES if packages is None else packages
    key = "models:" + repr(
        (
            tuple((model.label, str(model.path)) for model in model_entries),
            tuple((package.id, package.members) for package in package_entries),
        )
    )
    rows = _cached(key, 300, lambda: _model_rows(model_entries, package_entries))
    measured = read_measured_vram() if measured_reader is None else measured_reader()
    measurements = read_vram_measurements() if measurement_reader is None else measurement_reader()
    by_model = _measurements_by_model(rows, measurements)
    result: list[ModelRow] = []
    for row in rows:
        items = by_model.get(row["id"], [])
        value = measured.get(row["id"])
        if value is None:
            value = _latest_measurement_mb(items)
        result.append(
            {
                "id": row["id"],
                "category": row["category"],
                "installed": row["installed"],
                "size_bytes": row["size_bytes"],
                "estimated_vram_mb": row["estimated_vram_mb"],
                "real_vram_mb": value,
                "measurements": items,
                "modifier": row["modifier"],
                "merged_from": row["merged_from"],
                "filename": row["filename"],
                "notes": row["notes"],
            }
        )
    return result


def _package_rows(
    by_id: dict[str, ModelRow], models: Sequence[Any] | None = None, packages: Sequence[Any] | None = None
) -> list[ModelRow]:
    package_rows: list[ModelRow] = []
    model_entries = model_cfg.MODELS if models is None else models
    package_entries = PACKAGES if packages is None else packages
    models_by_label = {model.label: model for model in model_entries}
    for package in package_entries:
        members = [by_id.get(label) for label in package.members]
        if not all(member is not None for member in members):
            continue
        present = [member for member in members if member is not None]
        sizes = [member["size_bytes"] for member in present]
        known_sizes = [size for size in sizes if size is not None]
        estimate_for = {member["id"]: member["estimated_vram_mb"] for member in present}
        for label, n_cpu_moe in package.vram_cpu_moe:
            model = models_by_label.get(label)
            if model is None:
                continue
            try:
                estimate_for[label] = round(gguf_cpu_moe_estimate_mb(model.path, contexts.REPO_WORK, n_cpu_moe), 1)
            except (OSError, ValueError):
                estimate_for[label] = None

        def total(labels: tuple[str, ...], estimates: dict[str, float | None] = estimate_for) -> float | None:
            values = [estimates[label] for label in labels]
            if any(value is None for value in values):
                return None
            return round(sum(value for value in values if value is not None), 1)

        if package.vram_phases:
            phase_totals = [total(phase) for phase in package.vram_phases]
            estimated = (
                round(max(value for value in phase_totals if value is not None), 1)
                if phase_totals and all(value is not None for value in phase_totals)
                else None
            )
        else:
            labels = tuple(label for label in package.members if label not in package.vram_ignore)
            estimated = total(labels) if labels else None
        package_rows.append(
            {
                "id": package.id,
                "category": package.category,
                "installed": all(member["installed"] for member in present),
                "size_bytes": sum(known_sizes) if len(known_sizes) == len(sizes) else None,
                "estimated_vram_mb": estimated,
                "real_vram_mb": None,
                "measurements": [],
                "modifier": False,
                "merged_from": list(package.members),
                "filename": None,
                "notes": package.notes,
            }
        )
    return package_rows


def _model_rows(models: Sequence[Any] | None = None, packages: Sequence[Any] | None = None) -> list[ModelRow]:
    model_entries = model_cfg.MODELS if models is None else models
    package_entries = PACKAGES if packages is None else packages
    entries: list[tuple[tuple[str, str, bool, str], ModelRow]] = []
    for model in model_entries:
        installed = model.path.is_file()
        try:
            size = model.path.stat().st_size if installed else None
        except OSError:
            size = None
        row: ModelRow = {
            "id": model.label,
            "category": model.category,
            "installed": installed,
            "size_bytes": size,
            "estimated_vram_mb": (
                0.0
                if installed and model.label in CPU_ONLY_MODELS
                else model_vram_estimate_mb(model.category, model.path)
                if installed
                else None
            ),
            "real_vram_mb": None,
            "measurements": [],
            "modifier": model.label in CPU_ONLY_MODELS or str(model.filename or "").startswith(MODIFIER_PREFIXES),
            "merged_from": None,
            "filename": Path(model.filename).name if model.filename else None,
            "notes": model.notes,
        }
        key = (model.category, model.group, not installed, model.label.casefold())
        entries.append((key, row))
    entries.sort(key=lambda item: item[0])
    rows = [row for _key, row in entries]
    package_rows = _package_rows({row["id"]: row for row in rows}, model_entries, package_entries)
    covered = {member for package in package_rows for member in package["merged_from"] or []}
    return [*[row for row in rows if row["id"] not in covered], *package_rows]


def _ready(item: tuple[str, ServiceEndpoint]) -> bool:
    """One service's readiness probe, run beside the others instead of one after another."""
    _service_id, endpoint = item
    url = ready_url(endpoint.backend, endpoint.port) if endpoint.backend else f"http://127.0.0.1:{endpoint.port}/"
    return http_ready(url, timeout=0.4)


def service_endpoint(service_id: str) -> str:
    """The readiness URL of one configured service."""
    endpoint = SERVICE_ENDPOINTS[service_id]
    if endpoint.backend:
        return ready_url(endpoint.backend, endpoint.port)
    return f"http://127.0.0.1:{endpoint.port}/"


def service_rows() -> list[ServiceRow]:
    """Configured services and their current readiness, without starting or stopping anything.

    Readiness probing is the expensive part, so bursts of page loads share one 15-second result.
    Workbench actions invalidate it explicitly, so post-action reads are never stale.
    """
    return _cached("services", 15, _service_rows)


def _service_rows(
    *, listening: ListenerFinder | None = None, ready_probe: ReadyProbe | None = None
) -> list[ServiceRow]:
    finder = launch_util.listening_pids_by_port if listening is None else listening
    probe = _ready if ready_probe is None else ready_probe
    listeners = finder(endpoint.port for endpoint in SERVICE_ENDPOINTS.values())
    with ThreadPoolExecutor(max_workers=len(SERVICE_ENDPOINTS)) as pool:
        ready = dict(zip(SERVICE_ENDPOINTS, pool.map(probe, SERVICE_ENDPOINTS.items()), strict=True))
    return [
        {
            "id": service_id,
            "category": list(service_categories(service_id)),
            "port": endpoint.port,
            "internal_port": endpoint.internal_port,
            "ready": ready[service_id],
            "listening": bool(listeners.get(endpoint.port)),
            "pid": (listeners.get(endpoint.port) or [None])[0],
            "launch": SERVICE_BATS.get(service_id, ""),
        }
        for service_id, endpoint in SERVICE_ENDPOINTS.items()
    ]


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


def _run_views(area: str, name: str) -> list[str]:
    """Which workbench media views own one run, from the backend's single classification."""
    text = f"{area} {name}"
    if not IMAGE_RUN_NAME.search(text):
        return []
    return ["videogen"] if VIDEO_RUN_NAME.search(text) else ["images"]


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
    area = "/".join(relative.parts[:2])
    name = str(payload.get("name") or relative.as_posix())
    media_types = _run_views(area, name)
    if view is not None and view not in media_types:
        return None
    return {
        "area": area,
        "run_id": path.name,
        "name": name,
        "content_type": _run_content_type(root),
        "media_types": media_types,
        "status": _report_status(payload, report),
        "outcome": str(payload.get("outcome") or path.parent.name),
        "modified": modified,
        "report": report.relative_to(base).as_posix() if report.is_file() else "",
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
    return _cached(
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


def _walk_files(root: Path, depth: int = 0) -> list[Path]:
    if not root.is_dir() or depth > MAX_LOG_DEPTH:
        return []
    found: list[Path] = []
    try:
        entries = sorted(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            if entry.is_file() and entry.suffix.lower() in {".log", ".jsonl", ".txt", ".json"}:
                found.append(entry)
            elif entry.is_dir():
                found.extend(_walk_files(entry, depth + 1))
        except OSError:
            continue
    return found


def log_rows(*, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> list[LogRow]:
    """Recent log and generated files inside the allowlisted roots (cached 30 seconds)."""
    active_roots = LOG_ROOTS if roots is None else tuple(roots)
    return _cached(f"logs:{active_roots}:{base_dir}", 30, lambda: _log_rows(roots=active_roots, base_dir=base_dir))


def _log_rows(*, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> list[LogRow]:
    rows: list[LogRow] = []
    seen: set[Path] = set()
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    for root in LOG_ROOTS if roots is None else roots:
        for path in _walk_files(root):
            try:
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                rows.append({"path": path.relative_to(base).as_posix(), "modified": path.stat().st_mtime})
            except OSError:
                continue
    rows.sort(key=lambda row: row["modified"], reverse=True)
    return rows[:MAX_LOGS]


def _allowed_log(relative: str, *, roots: Sequence[Path] | None = None, base_dir: Path | None = None) -> Path:
    base = project_cfg.BASE_DIR if base_dir is None else base_dir
    path = (base / relative).resolve()
    allowed = tuple(root.resolve() for root in (LOG_ROOTS if roots is None else roots))
    if not any(path.is_relative_to(root) for root in allowed):
        raise ValueError("log path is outside the allowlisted roots")
    if not path.is_file():
        raise FileNotFoundError(relative)
    return path


def log_tail(
    relative: str, lines: int = 200, *, roots: Sequence[Path] | None = None, base_dir: Path | None = None
) -> str:
    """The last few lines of one allowlisted file, bounded before it is decoded."""
    path = _allowed_log(relative, roots=roots, base_dir=base_dir)
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(size - MAX_TAIL_BYTES, 0))
        raw = stream.read()
    return "\n".join(raw.decode("utf-8", errors="replace").splitlines()[-max(lines, 1) :])


def ui_metadata() -> dict[str, object]:
    """Backend-owned workbench labels, stage models, combinations and launch commands."""
    stage_rows: list[dict[str, object]] = []
    for stage in stages.STAGES:
        row: dict[str, object] = {
            "id": stage,
            "title": STAGE_TITLES[stage],
            "control": "select" if stage in SELECT_STAGES else "model",
        }
        if stage == "image":
            framework = DEFAULT_FRAMEWORKS["image"]
            row.update(model=base_cfg.SDCPP_SERVICE.model, framework=framework, service_id=framework, view="images")
        elif stage == "videogen":
            row.update(
                model=profile_cfg.default_videogen_model(), framework=DEFAULT_FRAMEWORKS["videogen"], view="videogen"
            )
        stage_rows.append(row)
    return {
        "stages": stage_rows,
        "coding": {
            "title": "Coding LLM",
            "model": coding_clients.DEFAULT_CODING_AGENT_MODEL,
            "framework": DEFAULT_FRAMEWORKS["llm-coding"],
            "service_id": DEFAULT_FRAMEWORKS["llm-coding"],
        },
        "combinations": list(stages.COMBINATIONS),
        "stage_modes": [{"id": mode, "title": MODE_TITLES[mode]} for mode in MODES],
        "commands": {view: list(commands) for view, commands in VIEW_COMMANDS.items()},
        "measurement_sections": [dict(section) for section in MEASUREMENT_SECTIONS],
        "evidence_filters": [
            {
                **{key: value for key, value in group.items() if key != "options"},
                "options": [dict(option) for option in group["options"]],
            }
            for group in EVIDENCE_FILTERS
        ],
        "gateway_links": {stage: dict(link) for stage, link in GATEWAY_LINKS.items()},
        "image_models": list(base_cfg.SDCPP_PROFILES),
        "image_samplers": list(IMAGE_SAMPLERS),
        "image_defaults": {
            name: {
                key: value
                for key, value in (("steps", args.get("steps")), ("cfg", args.get("cfg-scale")))
                if value is not None
            }
            for name, args in base_cfg.SDCPP_MODEL_ARGS.items()
            if "steps" in args or "cfg-scale" in args
        },
        "image_loras": (
            sorted(
                path.name
                for path in base_cfg.SDCPP_LORA_DIR.iterdir()
                if path.is_file() and path.suffix.lower() == ".safetensors"
            )
            if base_cfg.SDCPP_LORA_DIR.is_dir()
            else []
        ),
        "routes": dict(UI_ROUTES),
        "views": [dict(row) for row in WORKBENCH_VIEWS],
        "view_groups": [dict(row) for row in WORKBENCH_VIEW_GROUPS],
        "default_view": WORKBENCH_VIEWS[0]["id"],
        "memory_unit": memory_units.memory_unit().value,
        "memory_units": [unit.value for unit in memory_units.MemoryUnit],
        "links": ui_links(),
        "nonlocal_providers": [
            {"id": provider.provider, "label": provider.label}
            for provider in coding_clients.NONLOCAL_PROVIDERS.values()
        ],
    }


def status(*, seams: StatusSeams | None = None) -> dict[str, object]:
    """One dashboard response, with no write and no model start (cached 15 seconds)."""
    if seams is not None:
        return _status(seams)
    return _cached("status", 15, _status)


def _status(seams: StatusSeams | None = None) -> dict[str, object]:
    """Every section beside the others: the GPU sampler and readiness probes no longer queue in series."""
    active = StatusSeams() if seams is None else seams
    model_provider = model_rows if active.models is None else active.models
    service_provider = service_rows if active.services is None else active.services
    gpu_provider = _gpu_row if active.gpu is None else active.gpu
    ram_provider = _ram_row if active.ram is None else active.ram
    with ThreadPoolExecutor(max_workers=4) as pool:
        models_future = pool.submit(model_provider)
        gpu_future = pool.submit(gpu_provider)
        services_future = pool.submit(service_provider)
        ram_future = pool.submit(ram_provider)
        models = models_future.result()
        gpu = gpu_future.result()
        services = services_future.result()
        ram = ram_future.result()
    return {
        "workbench": {
            "host": base_cfg.WORKBENCH.host,
            "port": base_cfg.WORKBENCH.port,
            "platform": platform.platform(),
            "pid": os.getpid(),
        },
        "gpu": gpu,
        "ram": ram,
        "services": services,
        "models": {"total": len(models), "installed": sum(1 for row in models if row["installed"])},
    }
