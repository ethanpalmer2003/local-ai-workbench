"""Workbench model, measurement and LLM test-data read models."""

import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from src.benchmarks.shared.evidence import ENGINE_ALIASES
from src.config import launcher_base as base_cfg
from src.config import launcher_profiles as profile_cfg
from src.config import project_config as project_cfg
from src.config.coding_agent import clients as coding_clients
from src.config.models import api as model_cfg
from src.config.models.packages import (
    CPU_ONLY_MODELS,
    MODIFIER_PREFIXES,
    PACKAGES,
    ModelPackage,
    is_media_package,
    media_member_group,
)
from src.config.shared import contexts
from src.config.speech.asr.file_profiles import model_frameworks as asr_model_frameworks
from src.launchers.shared.services import framework_identity
from src.launchers.shared.services.service_lifecycle import stage_for_category
from src.launchers.shared.services.vram_estimate import (
    gguf_cpu_moe_estimate_mb,
    model_vram_estimate_mb,
    read_measured_vram,
    read_vram_measurements,
    stage_default_framework,
)
from src.launchers.speech.asr import selector as asr_selector
from src.launchers.workbench.cache import cached
from src.shared.io.json_values import number_value
from src.shared.platform.selection import WINDOWS_PLATFORM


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


def _llm_mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _llm_text(value: object) -> str:
    return str(value).strip() if value is not None else ""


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
    settings = _llm_mapping(payload.get("settings"))
    execution = _llm_mapping(settings.get("execution_context"))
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
    aliases = {WINDOWS_PLATFORM: "windows", "windows": "windows", "linux": "linux", "darwin": "macos", "macos": "macos"}
    return aliases.get(raw.casefold(), raw) or "-"


def _llm_context(row: dict[str, Any], payload: dict[str, Any]) -> str:
    row_settings = _llm_mapping(row.get("settings"))
    settings = _llm_mapping(payload.get("settings"))
    arguments = _llm_mapping(settings.get("arguments"))
    for value in (arguments.get("context"), settings.get("context"), row_settings.get("ctx_size"), row.get("context")):
        found = _llm_text(value)
        if found:
            return found
    return "-"


def _llm_test_row(row: object, payload: dict[str, Any], report: Path, root: Path) -> LLMTestRow | None:
    if not isinstance(row, dict):
        return None
    decode = number_value(row.get("decode_tokens_per_second"))
    prefill = number_value(row.get("cold_prefill_tokens_per_second"))
    if prefill is None:
        prefill = number_value(row.get("prefill_tokens_per_second"))
    if decode is None and prefill is None:
        return None
    settings = _llm_mapping(payload.get("settings"))
    arguments = _llm_mapping(settings.get("arguments"))
    features = _llm_text(row.get("features"))
    engine = _llm_text(row.get("engine")) or _llm_text(row.get("backend")) or "-"
    model_raw = _llm_text(row.get("model")) or _llm_text(row.get("identifier")) or "-"
    model_name = Path(model_raw.replace("\\", "/")).name
    samples = row.get("samples") if isinstance(row.get("samples"), int) else None
    if samples is None and isinstance(row.get("request_samples"), list):
        samples = len(row["request_samples"])
    prompt = number_value(row.get("prompt_tokens"))
    ttft = number_value(row.get("ttft_seconds"))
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


def _preferred_measurement_row(existing: dict[str, Any] | None, row: dict[str, Any], framework: str) -> bool:
    if existing is None:
        return True
    default_build = framework_identity.framework_build(framework)
    row_default = str(row.get("build") or "") == default_build
    existing_default = str(existing.get("build") or "") == default_build
    if row_default != existing_default:
        return row_default
    return str(row.get("updated") or "") >= str(existing.get("updated") or "")


def measurement_rows(measurements: Sequence[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """One preferred VRAM row per model, framework and stage combination, with default flags."""
    source = read_vram_measurements() if measurements is None else measurements
    rows: dict[tuple[str, str, str, str], dict[str, Any]] = {}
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
        default_model = model.casefold() in {name.casefold() for name in defaults_by_stage[stage]}
        row["default"] = default
        row["default_model"] = default_model
        row["section"] = _measurement_section(default, default_model)
        row["context_tokens"] = llm_contexts.get(model)
        key = (model, framework, stage, str(row.get("platform") or ""))
        existing = rows.get(key)
        if _preferred_measurement_row(existing, row, framework):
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


def _media_component_estimates(package: ModelPackage, estimates: dict[str, float | None]) -> dict[str, float | None]:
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
