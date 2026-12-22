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
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, TypedDict

from PIL import Image

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as model_cfg
from scripts.config.models.catalog import CATEGORIES as MODEL_CATEGORIES
from scripts.config.models.packages import CPU_ONLY_MODELS, MODIFIER_PREFIXES, PACKAGES
from scripts.config.shared import contexts
from scripts.launchers import launch_util
from scripts.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot
from scripts.launchers.shared.services.vram_estimate import (
    gguf_cpu_moe_estimate_mb,
    model_vram_estimate_mb,
    read_measured_vram,
    read_vram_measurements,
)
from scripts.launchers.speech.asr.shared import stages
from scripts.shared.image_formats import embedded_metadata, webp_bytes
from scripts.shared.io import atomic
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready

LOG_ROOTS = (project_cfg.LOGS_DIR, project_cfg.GENERATED_DIR)
RUN_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
MAX_RUNS = 25
MAX_LOGS = 80
MAX_TAIL_BYTES = 64 * 1024
MAX_LOG_DEPTH = 4
IMAGE_SAMPLERS = ("euler_a", "euler", "heun", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde", "uni_pc", "lcm")
OUTPUT_IMAGE_EXTENSIONS = {".jpeg", ".jpg", ".png", ".webp"}
OUTPUT_IMAGE_DEPTH = 6
MAX_IMAGE_UPLOAD_BYTES = 25 * 1024 * 1024


@dataclass(frozen=True)
class ServiceEndpoint:
    """One configured service endpoint. The single place its categories, port, launcher and gateway live."""

    category: tuple[str, ...]
    port: int
    backend: str | None = None
    internal_port: int | None = None
    launch: str = ""
    gateway: str | None = None

    def __post_init__(self) -> None:
        unknown = sorted(set(self.category) - set(MODEL_CATEGORIES))
        if unknown:
            raise ValueError(f"Unknown model catalog categories for service: {', '.join(unknown)}")


ListenerMap = dict[int, list[int]]
ListenerFinder = Callable[..., ListenerMap]
ReadyProbe = Callable[[tuple[str, ServiceEndpoint]], bool]


COMFYUI_BAT = "bat/windows/browser/comfyui/launch_comfyui.bat"
SERVICE_ENDPOINTS: dict[str, ServiceEndpoint] = {
    "llamacpp": ServiceEndpoint(
        ("llm-chat", "llm-coding"),
        base_cfg.LLAMACPP_SERVICE.port,
        "llamacpp",
        launch="bat/windows/launch_llamacpp_pi_agent.bat",
        gateway="/gateway/llamacpp/v1/models",
    ),
    "audiocpp": ServiceEndpoint(
        ("asr", "tts"),
        speech_cfg.AUDIOCPP_SERVICE.port,
        "audiocpp",
        speech_cfg.AUDIOCPP_SERVICE.internal_port,
        gateway="/gateway/audiocpp/v1/models",
    ),
    "sdcpp": ServiceEndpoint(
        ("image", "video"),
        base_cfg.SDCPP_SERVICE.port,
        "sdcpp",
        base_cfg.SDCPP_SERVICE.internal_port,
        launch="bat/windows/browser/launch_sdcpp.bat",
        gateway="/gateway/sdcpp/v1/models",
    ),
    "comfyui": ServiceEndpoint(
        ("image", "video"), base_cfg.COMFYUI_PORT, launch=COMFYUI_BAT, gateway="/gateway/comfyui/"
    ),
    "koboldcpp": ServiceEndpoint(
        ("asr", "llm-chat", "tts"),
        speech_cfg.KOBOLDCPP_PORT,
        "koboldcpp",
        speech_cfg.KOBOLDCPP_SERVICE.streaming_ui_port,
        launch="bat/windows/browser/launch_kobold.bat",
        gateway="/gateway/koboldcpp/",
    ),
    "strata": ServiceEndpoint(
        ("llm-coding",), coding_clients.STRATA_SERVICE.port, "strata", launch="bat/windows/launch_strata_pi_agent.bat"
    ),
}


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
    "video": (SERVICE_BATS["comfyui"], SERVICE_BATS["sdcpp"]),
    "benchmarks": BENCHMARK_BATS,
}
STAGE_TITLES = {"asr": "ASR", "tts": "TTS", "llm": "LLM", "image": "Image", "video": "Video"}
SELECT_STAGES = frozenset({"asr", "tts", "llm"})
GATEWAY_LINKS: dict[str, dict[str, str]] = {
    service_id: {"label": service_id, "href": endpoint.gateway}
    for service_id, endpoint in SERVICE_ENDPOINTS.items()
    if endpoint.gateway
}
UI_ROUTES: dict[str, str] = {
    "practice": "/practice?embed=workbench",
    "speech_test": "/test/?embed=workbench",
    "tts_comparison": "/test/?embed=comparison",
    "llama_ui": "/?ui=llama",
    "speech_settings": "/test/?embed=settings",
}
IMAGE_RUN_NAME = re.compile(r"sdcpp|comfyui", re.IGNORECASE)
VIDEO_RUN_NAME = re.compile(r"video|ltx", re.IGNORECASE)


class RunRow(TypedDict):
    area: str
    run_id: str
    name: str
    status: str
    outcome: str
    modified: float
    report: str


class LogRow(TypedDict):
    path: str
    modified: float


class OutputImageRow(TypedDict):
    path: str
    name: str
    folder: str
    modified: float
    size_bytes: int
    width: int | None
    height: int | None
    has_metadata: bool


class OutputImages(TypedDict):
    folder: str
    folders: list[str]
    folders_with_metadata: list[str]
    images: list[OutputImageRow]


class GpuRow(TypedDict):
    used_mb: float
    total_mb: float | None
    available_mb: float | None
    process_used_mb: float | None
    adapter_id: str | None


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
    by_model: dict[str, list[dict[str, Any]]] = {}
    for item in measurements:
        by_model.setdefault(str(item["model_id"]), []).append(item)
    return [
        {
            "id": row["id"],
            "category": row["category"],
            "installed": row["installed"],
            "size_bytes": row["size_bytes"],
            "estimated_vram_mb": row["estimated_vram_mb"],
            "real_vram_mb": measured.get(row["id"]),
            "measurements": by_model.get(row["id"], []),
            "modifier": row["modifier"],
            "merged_from": row["merged_from"],
            "filename": row["filename"],
            "notes": row["notes"],
        }
        for row in rows
    ]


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
            "filename": model.filename,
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
            "category": list(endpoint.category),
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
    return ["video"] if VIDEO_RUN_NAME.search(text) else ["images"]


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
    if view is not None and view not in _run_views(area, name):
        return None
    return {
        "area": area,
        "run_id": path.name,
        "name": name,
        "status": _report_status(payload, report),
        "outcome": str(payload.get("outcome") or path.parent.name),
        "modified": modified,
        "report": report.relative_to(base).as_posix() if report.is_file() else "",
    }


def recent_runs(
    limit: int = MAX_RUNS, view: str | None = None, *, roots: Sequence[Path] | None = None, base_dir: Path | None = None
) -> list[RunRow]:
    """The newest run folders under the configured evidence roots (cached 30 seconds)."""
    active_roots = RUN_ROOTS if roots is None else tuple(roots)
    key = f"runs:{limit}:{view or ''}:{active_roots}:{base_dir}"
    return _cached(key, 30, lambda: _recent_runs(limit, view, roots=active_roots, base_dir=base_dir))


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


def _recent_runs(limit: int, view: str | None, roots: Sequence[Path], base_dir: Path | None) -> list[RunRow]:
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
    for _modified, path, root in candidates:
        row = _run_row(path, root, view, base_dir=base_dir)
        if row is not None:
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


def _output_roots(root: Path | None = None) -> dict[str, Path]:
    """Display root name to folder: proxy outputs under images, workbench outputs under my-images."""
    if root is not None:
        return {"images": root.resolve()}
    return {"images": project_cfg.SDCPP_OUTPUT_DIR.resolve(), "my-images": project_cfg.MY_IMAGES_DIR.resolve()}


def _split_output_path(relative: str, roots: dict[str, Path]) -> tuple[str, Path]:
    """Root name and contained target for one prefixed display path (unprefixed means the images root)."""
    parts = relative.split("/") if relative else []
    if parts and parts[0] in roots:
        name = parts[0]
        rest = "/".join(parts[1:])
    else:
        name = "images" if "images" in roots else next(iter(roots))
        rest = relative
    active_root = roots[name]
    path = (active_root / rest).resolve() if rest else active_root
    if not path.is_relative_to(active_root):
        raise ValueError("output image path is outside the output images folder")
    return name, path


def _output_image_files(current: Path, depth: int) -> list[Path]:
    """Image files at or below one folder, in sorted walk order, within the depth bound."""
    found: list[Path] = []

    def collect(folder: Path, level: int) -> None:
        try:
            entries = sorted(folder.iterdir(), key=lambda entry: entry.name.casefold())
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_file() and entry.suffix.lower() in OUTPUT_IMAGE_EXTENSIONS:
                    found.append(entry)
                elif entry.is_dir() and not entry.is_symlink() and level < OUTPUT_IMAGE_DEPTH:
                    collect(entry, level + 1)
            except OSError:
                continue

    collect(current, depth)
    return found


def _has_metadata(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            return bool(embedded_metadata(image))
    except (OSError, SyntaxError, ValueError):
        return False


def _output_folders(roots: dict[str, Path]) -> tuple[list[str], list[str]]:
    """Every folder at or above an image file, beside those at or above a metadata-bearing image."""
    folders: set[str] = set()
    with_metadata: set[str] = set()
    for name, root in roots.items():
        for path in _output_image_files(root, 1):
            parent = path.parent.relative_to(root).as_posix()
            parts = [] if parent == "." else parent.split("/")
            chain = [name]
            for index in range(1, len(parts) + 1):
                chain.append(f"{name}/{'/'.join(parts[:index])}")
            folders.update(chain)
            if _has_metadata(path):
                with_metadata.update(chain)
    return sorted(folders), sorted(with_metadata)


def _output_image_row(path: Path, root: Path, prefix: str = "") -> OutputImageRow | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    width: int | None = None
    height: int | None = None
    has_metadata = False
    try:
        with Image.open(path) as image:
            width, height = image.size
            has_metadata = bool(embedded_metadata(image))
    except (OSError, SyntaxError, ValueError):
        pass
    relative = path.relative_to(root)
    folder = relative.parent.as_posix()
    display_folder = "" if folder == "." else folder
    return {
        "path": f"{prefix}/{relative.as_posix()}" if prefix else relative.as_posix(),
        "name": path.name,
        "folder": f"{prefix}/{display_folder}" if display_folder else prefix,
        "modified": stat.st_mtime,
        "size_bytes": stat.st_size,
        "width": width,
        "height": height,
        "has_metadata": has_metadata,
    }


def output_images(folder: str = "", *, root: Path | None = None) -> OutputImages:
    """Image files at or below one output folder, beside every folder that holds images.

    An empty folder means every root. A prefixed folder (images/... or my-images/...) means that subtree.
    """
    roots = _output_roots(root)
    if folder:
        name, target = _split_output_path(folder, roots)
        if not target.is_dir():
            raise FileNotFoundError(folder)
        targets = [(name, roots[name], target)]
        rest = target.relative_to(roots[name]).as_posix()
        current = name if rest == "." else f"{name}/{rest}"
    else:
        targets = [(name, active_root, active_root) for name, active_root in roots.items()]
        current = ""
    rows: list[OutputImageRow] = []
    for name, active_root, target in targets:
        for path in _output_image_files(target, 1):
            row = _output_image_row(path, active_root, name)
            if row is not None:
                rows.append(row)
    rows.sort(key=lambda row: row["path"].casefold())
    folders, folders_with_metadata = _output_folders(roots)
    return {"folder": current, "folders": folders, "folders_with_metadata": folders_with_metadata, "images": rows}


def output_image_file(relative: str, *, root: Path | None = None) -> Path:
    """The one contained output image file a prefixed display path names."""
    _name, path = _split_output_path(relative, _output_roots(root))
    if not path.is_file() or path.suffix.lower() not in OUTPUT_IMAGE_EXTENSIONS:
        raise FileNotFoundError(relative)
    return path


def output_image_details(relative: str, *, root: Path | None = None) -> dict[str, object]:
    """One output image row plus the exact generation metadata stored in the file."""
    roots = _output_roots(root)
    prefix, path = _split_output_path(relative, roots)
    path = output_image_file(relative, root=root)
    row = _output_image_row(path, roots[prefix], prefix)
    if row is None:
        raise FileNotFoundError(relative)
    try:
        with Image.open(path) as image:
            metadata = embedded_metadata(image)
    except (OSError, SyntaxError, ValueError):
        metadata = ""
    return {**row, "metadata": metadata}


def image_file_details(data: bytes) -> dict[str, object]:
    """Generation metadata and size read from uploaded image bytes, without saving them."""
    try:
        with Image.open(BytesIO(data)) as image:
            return {
                "width": image.width,
                "height": image.height,
                "format": image.format or "",
                "metadata": embedded_metadata(image),
            }
    except (OSError, SyntaxError, ValueError) as error:
        raise ValueError("uploaded file is not a readable image") from error


def save_workbench_image(data: bytes, model: str) -> str:
    """Save one workbench generation under my-images in the proxy model layout, as WebP with metadata."""
    profile = model if model in base_cfg.SDCPP_MODEL_KEYS else base_cfg.SDCPP_SERVICE.model
    folder = project_cfg.MY_IMAGES_DIR / base_cfg.SDCPP_MODEL_KEYS[profile]
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    path = folder / f"sdcpp_{stamp}_0.webp"
    atomic.write_bytes(path, webp_bytes(data))
    return path.relative_to(project_cfg.OUTPUT_DIR).as_posix()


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
            row.update(model=base_cfg.SDCPP_SERVICE.model, framework="sdcpp", service_id="sdcpp", view="images")
        elif stage == "video":
            row.update(model=profile_cfg.default_video_model(), framework="comfyui", view="video")
        stage_rows.append(row)
    return {
        "stages": stage_rows,
        "coding": {
            "title": "Coding LLM",
            "model": coding_clients.DEFAULT_CODING_AGENT_MODEL,
            "framework": "strata",
            "service_id": "strata",
        },
        "combinations": list(stages.COMBINATIONS),
        "commands": {view: list(commands) for view, commands in VIEW_COMMANDS.items()},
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
    with ThreadPoolExecutor(max_workers=3) as pool:
        models_future = pool.submit(model_provider)
        gpu_future = pool.submit(gpu_provider)
        services_future = pool.submit(service_provider)
        models = models_future.result()
        gpu = gpu_future.result()
        services = services_future.result()
    return {
        "workbench": {
            "host": base_cfg.WORKBENCH.host,
            "port": base_cfg.WORKBENCH.port,
            "platform": platform.platform(),
            "pid": os.getpid(),
        },
        "gpu": gpu,
        "services": services,
        "models": {"total": len(models), "installed": sum(1 for row in models if row["installed"])},
    }
