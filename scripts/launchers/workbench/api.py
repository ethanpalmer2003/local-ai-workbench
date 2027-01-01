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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

import requests

from scripts.benchmarks.shared.evidence import ENGINE_ALIASES
from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import project_config as project_cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as model_cfg
from scripts.config.models.packages import (
    CPU_ONLY_MODELS,
    MEDIA_CATEGORIES,
    MODIFIER_PREFIXES,
    PACKAGES,
    is_media_package,
    media_member_group,
)
from scripts.config.shared import contexts
from scripts.config.shared.framework_taxonomy import PURPOSE_TITLES
from scripts.config.speech.asr.file_profiles import model_frameworks as asr_model_frameworks
from scripts.launchers import launch_util
from scripts.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot
from scripts.launchers.runtime.memory_consumers import RamRow, ram_snapshot
from scripts.launchers.shared.log_evidence import LogRow
from scripts.launchers.shared.log_evidence import log_rows as _log_rows
from scripts.launchers.shared.log_evidence import log_tail as log_tail
from scripts.launchers.shared.services.service_lifecycle import stage_for_category
from scripts.launchers.shared.services.vram_estimate import (
    gguf_cpu_moe_estimate_mb,
    model_vram_estimate_mb,
    read_measured_vram,
    read_vram_measurements,
    stage_default_framework,
)
from scripts.launchers.speech.asr import selector as asr_selector
from scripts.launchers.workbench import ui_metadata as ui_metadata_mod
from scripts.launchers.workbench.endpoints import LISTENER_ENDPOINTS, ServiceEndpoint, service_categories
from scripts.launchers.workbench.endpoints import SERVICE_ENDPOINTS as SERVICE_ENDPOINTS
from scripts.shared.io.paths import display_path
from scripts.shared.processes import ready_url
from scripts.shared.wait import http_ready

RUN_ROOTS = (project_cfg.TEST_OUTPUT_DIR, project_cfg.BENCHMARK_OUTPUT_DIR)
MAX_RUNS = 25

SERVICE_BATS = ui_metadata_mod.SERVICE_BATS
VIEW_COMMANDS = ui_metadata_mod.VIEW_COMMANDS
GATEWAY_LINKS = ui_metadata_mod.GATEWAY_LINKS
ui_metadata = ui_metadata_mod.ui_metadata
ui_links = ui_metadata_mod.ui_links
gateway_href = ui_metadata_mod.gateway_href


ListenerMap = dict[int, list[int]]
ListenerFinder = Callable[..., ListenerMap]
ReadyProbe = Callable[[tuple[str, ServiceEndpoint]], bool]
LoadedProbe = Callable[[tuple[str, ServiceEndpoint]], bool | None]
FrameworkProbe = Callable[[tuple[str, ServiceEndpoint]], bool | None]
LAZY_MODEL_SERVICES = frozenset({"llamacpp", "polystrata", "audiocpp", "sdcpp", "comfyui", "openwebui"})


class ModelRow(TypedDict):
    id: str
    category: str
    installed: bool
    size_bytes: int | None
    estimated_vram_mb: float | None
    real_vram_mb: float | None
    context_tokens: int | None
    measurements: list[dict[str, Any]]
    modifier: bool
    media: bool
    group: str
    files: list[str]
    frameworks: list[str]
    components: list[str] | None
    datetime: str | None
    text_encoder_vram_mb: float | None
    diffusion_vram_mb: float | None
    filename: str | None
    notes: str


class LLMTestRow(TypedDict):
    framework: str
    platform: str
    model: str
    build: str
    profile: str
    context: str
    decode: float | None
    prefill: float | None
    ttft: float | None
    prompt: float | None
    samples: int | None
    date: str


LLM_REPORT_PATTERNS = (
    "inference_engines/benchmark_coding_engines/**/report.json",
    "llm/benchmark_inference_engines/**/report.json",
)
LLM_SHARD = re.compile(r"-\d{5}-of-\d{5}(?=\.gguf|$)")
LLM_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _llm_text(value: object) -> str:
    return str(value).strip() if value is not None else ""


def _llm_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _llm_feature(text: str, key: str) -> str:
    match = re.search(rf"\b{re.escape(key)}\s+([^;]+)", text)
    return match.group(1).strip() if match else ""


def _llm_report_date(report: Path, root: Path) -> str:
    for part in report.relative_to(root).parts:
        if LLM_DATE.match(part):
            return part
    try:
        return datetime.fromtimestamp(report.stat().st_mtime).date().isoformat()
    except OSError:
        return ""


def _llm_platform(row: dict[str, Any], payload: dict[str, Any], report: Path, root: Path) -> str:
    settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else {}
    execution = settings.get("execution_context") if isinstance(settings.get("execution_context"), dict) else {}
    raw = _llm_text(execution.get("platform")) or _llm_text(payload.get("platform")) or _llm_text(row.get("platform"))
    if not raw:
        for part in report.relative_to(root).parts:
            lowered = part.casefold()
            if lowered.startswith("windows"):
                raw = "windows"
                break
            if lowered.startswith("linux"):
                raw = "linux"
                break
            if lowered.startswith("macos"):
                raw = "macos"
                break
    aliases = {"win32": "windows", "windows": "windows", "linux": "linux", "darwin": "macos", "macos": "macos"}
    return aliases.get(raw.casefold(), raw) or "-"


def _llm_context(row: dict[str, Any], payload: dict[str, Any]) -> str:
    row_settings = row.get("settings") if isinstance(row.get("settings"), dict) else {}
    settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else {}
    arguments = settings.get("arguments") if isinstance(settings.get("arguments"), dict) else {}
    for value in (arguments.get("context"), settings.get("context"), row_settings.get("ctx_size"), row.get("context")):
        found = _llm_text(value)
        if found:
            return found
    return "-"


def _llm_test_row(row: object, payload: dict[str, Any], report: Path, root: Path) -> LLMTestRow | None:
    if not isinstance(row, dict):
        return None
    decode = _llm_number(row.get("decode_tokens_per_second"))
    prefill = _llm_number(row.get("cold_prefill_tokens_per_second"))
    if prefill is None:
        prefill = _llm_number(row.get("prefill_tokens_per_second"))
    if decode is None and prefill is None:
        return None
    settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else {}
    arguments = settings.get("arguments") if isinstance(settings.get("arguments"), dict) else {}
    features = _llm_text(row.get("features"))
    engine = _llm_text(row.get("engine")) or _llm_text(row.get("backend")) or "-"
    model_raw = _llm_text(row.get("model")) or _llm_text(row.get("identifier")) or "-"
    model_name = Path(model_raw.replace("\\", "/")).name
    samples = row.get("samples") if isinstance(row.get("samples"), int) else None
    if samples is None and isinstance(row.get("request_samples"), list):
        samples = len(row["request_samples"])
    prompt = _llm_number(row.get("prompt_tokens"))
    ttft = _llm_number(row.get("ttft_seconds"))
    return {
        "framework": ENGINE_ALIASES.get(engine.casefold(), engine) or engine,
        "platform": _llm_platform(row, payload, report, root),
        "model": LLM_SHARD.sub("", model_name),
        "build": _llm_text(arguments.get("build"))
        or _llm_feature(features, "build")
        or _llm_text(row.get("backend"))
        or "-",
        "profile": _llm_text(arguments.get("profile"))
        or _llm_feature(features, "profile")
        or _llm_text(row.get("identifier"))
        or _llm_text(row.get("quant"))
        or "-",
        "context": _llm_context(row, payload),
        "decode": round(decode, 1) if decode is not None else None,
        "prefill": round(prefill, 1) if prefill is not None else None,
        "ttft": round(ttft, 3) if ttft is not None else None,
        "prompt": round(prompt, 1) if prompt is not None else None,
        "samples": samples,
        "date": _llm_report_date(report, root),
    }


def _llm_test_rows(root: Path) -> list[LLMTestRow]:
    latest: dict[tuple[str, str, str, str, str], tuple[tuple[str, str], LLMTestRow]] = {}
    for pattern in LLM_REPORT_PATTERNS:
        for report in sorted(root.glob(pattern)):
            try:
                payload = json.loads(report.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            results = payload.get("results")
            if not isinstance(results, list):
                continue
            for row in results:
                record = _llm_test_row(row, payload, report, root)
                if record is None:
                    continue
                key = (record["platform"], record["framework"], record["model"], record["profile"], record["build"])
                order = (record["date"], report.as_posix())
                if key not in latest or order > latest[key][0]:
                    latest[key] = (order, record)
    return sorted(
        (record for _, record in latest.values()),
        key=lambda row: (
            row["framework"].casefold(),
            row["model"].casefold(),
            row["profile"].casefold(),
            row["build"].casefold(),
        ),
    )


def llm_test_rows(root: Path | None = None) -> list[LLMTestRow]:
    base = project_cfg.BENCHMARK_OUTPUT_DIR if root is None else root
    return cached(f"llm-test-data:{base}", 30, lambda: _llm_test_rows(base))


class ServiceRow(TypedDict):
    id: str
    category: list[str]
    port: int
    internal_port: int | None
    ready: bool
    listening: bool
    listener_kind: str
    framework_loaded: bool | None
    loaded: bool | None
    pid: int | None
    launch: str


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


class GpuRow(TypedDict):
    used_mb: float
    total_mb: float | None
    available_mb: float | None
    process_used_mb: float | None
    adapter_id: str | None


def _ram_row() -> RamRow | None:
    """Host RAM totals and usage in bytes, for the header and offload planning."""
    return ram_snapshot()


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


def cached[T](key: str, ttl: float, produce: Callable[[], T]) -> T:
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
    for key in ("services", "status", "memory-consumers"):
        _cache.pop(key, None)


MODEL_FILE_SUFFIXES = (".gguf", ".safetensors", ".bin", ".pt", ".pth", ".ckpt", ".onnx")


def _measurement_model_name(model_id: str) -> str:
    name = model_id.rsplit("/", 1)[-1]
    suffix = Path(name).suffix.lower()
    return name[: -len(suffix)] if suffix in MODEL_FILE_SUFFIXES else name


def _llm_contexts() -> dict[str, int]:
    contexts_by_model: dict[str, int] = {}
    for entry in model_cfg.MODELS:
        context = contexts.model_context(entry.category)
        if context is not None:
            contexts_by_model[_measurement_model_name(entry.label)] = context
    return contexts_by_model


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
        names.add(_measurement_model_name(label))
        for package in PACKAGES:
            if label in package.members:
                names.add(_measurement_model_name(package.id))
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
    """One latest VRAM row per model, framework and stage combination, with default flags."""
    source = read_vram_measurements() if measurements is None else measurements
    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    defaults_by_stage: dict[str, set[str]] = {}
    llm_contexts = _llm_contexts()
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
        row["context_tokens"] = llm_contexts.get(model)
        key = (model, framework, stage, str(row.get("platform") or ""))
        existing = rows.get(key)
        if existing is None or str(row.get("updated") or "") >= str(existing.get("updated") or ""):
            rows[key] = row
    return list(rows.values())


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


def _relative_model_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(project_cfg.DATA_DIR.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _model_group(category: str, modifier: bool) -> str:
    if modifier:
        return "modifiers"
    return stage_for_category(category) or "other"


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
    rows = cached(key, 300, lambda: _raw_model_rows(model_entries, package_entries))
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
                "context_tokens": row["context_tokens"],
                "measurements": items,
                "modifier": row["modifier"],
                "media": row["media"],
                "group": row["group"],
                "files": row["files"],
                "frameworks": row["frameworks"],
                "components": row["components"],
                "datetime": row["datetime"],
                "text_encoder_vram_mb": row["text_encoder_vram_mb"],
                "diffusion_vram_mb": row["diffusion_vram_mb"],
                "filename": row["filename"],
                "notes": row["notes"],
            }
        )
    return result


def _estimate_total(labels: tuple[str, ...], estimates: dict[str, float | None]) -> float | None:
    values = [estimates[label] for label in labels]
    if any(value is None for value in values):
        return None
    return round(sum(value for value in values if value is not None), 1)


def _media_component_estimates(package: Any, estimates: dict[str, float | None]) -> dict[str, float | None]:
    groups: dict[str, list[str]] = {"text_encoder": [], "diffusion": []}
    for label in package.members:
        if label in package.vram_ignore:
            continue
        groups[media_member_group(label)].append(label)
    return {role: _estimate_total(tuple(labels), estimates) if labels else None for role, labels in groups.items()}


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

        if package.vram_phases:
            phase_totals = [_estimate_total(phase, estimate_for) for phase in package.vram_phases]
            estimated = (
                round(max(value for value in phase_totals if value is not None), 1)
                if phase_totals and all(value is not None for value in phase_totals)
                else None
            )
        else:
            labels = tuple(label for label in package.members if label not in package.vram_ignore)
            estimated = _estimate_total(labels, estimate_for) if labels else None
        media = is_media_package(package)
        media_estimates = _media_component_estimates(package, estimate_for) if media else {}
        text_encoder_mb = media_estimates.get("text_encoder")
        diffusion_mb = media_estimates.get("diffusion")
        files = [path for member in present for path in member["files"]]
        frameworks = sorted({item for member in present for item in member["frameworks"]})
        package_rows.append(
            {
                "id": package.id,
                "category": package.category,
                "installed": all(member["installed"] for member in present),
                "size_bytes": sum(known_sizes) if len(known_sizes) == len(sizes) else None,
                "estimated_vram_mb": estimated,
                "real_vram_mb": None,
                "context_tokens": contexts.model_context(package.category),
                "measurements": [],
                "modifier": False,
                "media": media,
                "group": _model_group(package.category, False),
                "files": files,
                "frameworks": frameworks,
                "components": list(package.members),
                "datetime": max((member["datetime"] for member in present if member["datetime"]), default=None),
                "text_encoder_vram_mb": text_encoder_mb,
                "diffusion_vram_mb": diffusion_mb,
                "filename": None,
                "notes": package.notes,
            }
        )
    return package_rows


def _raw_model_rows(models: Sequence[Any] | None = None, packages: Sequence[Any] | None = None) -> list[ModelRow]:
    model_entries = model_cfg.MODELS if models is None else models
    package_entries = PACKAGES if packages is None else packages
    entries: list[tuple[tuple[str, str, bool, str], ModelRow]] = []
    frameworks = asr_model_frameworks()
    for model in model_entries:
        installed = model.path.is_file()
        try:
            stat = model.path.stat() if installed else None
        except OSError:
            stat = None
        size = stat.st_size if stat else None
        stamp = datetime.fromtimestamp(stat.st_mtime, UTC).strftime("%Y-%m-%d %H:%M") if stat else None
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
            "context_tokens": contexts.model_context(model.category),
            "measurements": [],
            "modifier": model.label in CPU_ONLY_MODELS or str(model.filename or "").startswith(MODIFIER_PREFIXES),
            "media": False,
            "group": _model_group(
                model.category,
                model.label in CPU_ONLY_MODELS or str(model.filename or "").startswith(MODIFIER_PREFIXES),
            ),
            "files": [_relative_model_path(model.path)],
            "frameworks": list(frameworks.get(model.label, ())),
            "components": None,
            "datetime": stamp,
            "text_encoder_vram_mb": None,
            "diffusion_vram_mb": None,
            "filename": Path(model.filename).name if model.filename else None,
            "notes": model.notes,
        }
        key = (model.category, model.group, not installed, model.label.casefold())
        entries.append((key, row))
    entries.sort(key=lambda item: item[0])
    rows = [row for _key, row in entries]
    package_rows = _package_rows({row["id"]: row for row in rows}, model_entries, package_entries)
    covered = {member for package in package_rows for member in package["components"] or []}
    return [*[row for row in rows if row["id"] not in covered], *package_rows]


def _ready(item: tuple[str, ServiceEndpoint]) -> bool:
    """One service's readiness probe, run beside the others instead of one after another."""
    _service_id, endpoint = item
    url = ready_url(endpoint.backend, endpoint.port) if endpoint.backend else f"http://127.0.0.1:{endpoint.port}/"
    return http_ready(url, timeout=0.4)


def _lazy_health(item: tuple[str, ServiceEndpoint]) -> dict[str, object] | None:
    service_id, endpoint = item
    if service_id not in LAZY_MODEL_SERVICES:
        return None
    try:
        response = requests.get(f"http://127.0.0.1:{endpoint.port}/health", timeout=0.4)
        if not response.ok:
            return None
        payload = response.json()
    except (requests.RequestException, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _framework_loaded(item: tuple[str, ServiceEndpoint]) -> bool | None:
    """Whether a lazy proxy has its framework backend process running."""
    service_id, endpoint = item
    if service_id == "koboldcpp":
        port = endpoint.internal_port
        return bool(port and http_ready(ready_url("koboldcpp", port), timeout=0.4))
    payload = _lazy_health(item)
    if payload is None:
        return None
    backend = payload.get("backend")
    return backend == "loaded" if isinstance(backend, str) else None


def _loaded_state(item: tuple[str, ServiceEndpoint]) -> bool | None:
    """Whether the model weights are loaded. ComfyUI loads models per workflow, so unknown while up."""
    service_id, _endpoint = item
    if service_id not in LAZY_MODEL_SERVICES:
        return None
    framework = _framework_loaded(item)
    if service_id == "comfyui":
        return False if framework is False else None
    return framework


def service_endpoint(service_id: str) -> str:
    """The readiness URL of one configured service."""
    endpoint = LISTENER_ENDPOINTS[service_id]
    if endpoint.backend:
        return ready_url(endpoint.backend, endpoint.port)
    return f"http://127.0.0.1:{endpoint.port}/"


def service_rows() -> list[ServiceRow]:
    """Configured services and their current readiness, without starting or stopping anything.

    Readiness probing is the expensive part, so bursts of page loads share one 15-second result.
    Workbench actions invalidate it explicitly, so post-action reads are never stale.
    """
    return cached("services", 15, _service_rows)


def _service_rows(
    *,
    listening: ListenerFinder | None = None,
    ready_probe: ReadyProbe | None = None,
    loaded_probe: LoadedProbe | None = None,
    framework_probe: FrameworkProbe | None = None,
) -> list[ServiceRow]:
    finder = launch_util.listening_pids_by_port if listening is None else listening
    probe = _ready if ready_probe is None else ready_probe
    loaded_probe_fn = _loaded_state if loaded_probe is None else loaded_probe
    framework_probe_fn = _framework_loaded if framework_probe is None else framework_probe
    listeners = finder(endpoint.port for endpoint in LISTENER_ENDPOINTS.values())
    custom = ready_probe is not None or loaded_probe is not None or framework_probe is not None
    if custom:
        active = list(LISTENER_ENDPOINTS.items())
        ready, loaded, framework = {}, {}, {}
    else:
        active = [item for item in LISTENER_ENDPOINTS.items() if listeners.get(item[1].port)]
        ready = dict.fromkeys(LISTENER_ENDPOINTS, False)
        loaded = dict.fromkeys(LISTENER_ENDPOINTS)
        framework = {service_id: False if service_id == "koboldcpp" else None for service_id in LISTENER_ENDPOINTS}
    if active:
        ids = [service_id for service_id, _endpoint in active]
        with ThreadPoolExecutor(max_workers=len(active)) as pool:
            ready.update(zip(ids, pool.map(probe, active), strict=True))
            loaded.update(zip(ids, pool.map(loaded_probe_fn, active), strict=True))
            framework.update(zip(ids, pool.map(framework_probe_fn, active), strict=True))
    return [
        {
            "id": service_id,
            "category": list(service_categories(service_id)),
            "port": endpoint.port,
            "internal_port": endpoint.internal_port,
            "ready": ready[service_id],
            "listening": bool(listeners.get(endpoint.port)),
            "listener_kind": endpoint.listener_kind,
            "framework_loaded": framework[service_id],
            "loaded": loaded[service_id],
            "pid": (listeners.get(endpoint.port) or [None])[0],
            "launch": SERVICE_BATS.get(service_id, ""),
        }
        for service_id, endpoint in LISTENER_ENDPOINTS.items()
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


def status(*, seams: StatusSeams | None = None) -> dict[str, object]:
    """One dashboard response, with no write and no model start (cached 15 seconds)."""
    if seams is not None:
        return _status(seams)
    return cached("status", 15, _status)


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
