"""Static VRAM estimates from model files and GGUF metadata. Never loads weights."""

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.models.gguf_metadata import inspect_metadata, read_metadata
from scripts.config.shared import contexts
from scripts.launchers.shared.services import framework_identity

MIB = 1024 * 1024
COMPUTE_ALLOWANCE_MIB = 400.0
Record = dict[str, Any]
StageRecords = dict[str, Record]
BuildRecords = dict[str, StageRecords]
FrameworkRecords = dict[str, BuildRecords]
ModelRecords = dict[str, FrameworkRecords]


def _kv_cache_mib(meta: dict[str, Any], ctx: int, bytes_per_elem: float) -> float:
    """GQA models expose head_count_kv. MHA models only have head_count.

    SWA models (gemma family): most layers only cache the sliding window
      gemma pattern is 5 SWA layers : 1 full-attention layer
    K + V across all layers
    """
    arch = str(meta.get("general.architecture", "llama"))
    layers = int(meta.get(f"{arch}.block_count", 0))
    kv_heads = int(meta.get(f"{arch}.attention.head_count_kv", meta.get(f"{arch}.attention.head_count", 0)) or 0)
    key_len = int(meta.get(f"{arch}.attention.key_length", 0))
    value_len = int(meta.get(f"{arch}.attention.value_length", 0))
    if not (layers and kv_heads and key_len and value_len):
        return 0.0

    interval = int(meta.get(f"{arch}.full_attention_interval", 0) or 0)
    if interval > 1:
        layers = max(1, layers // interval)
    swa = int(meta.get(f"{arch}.attention.sliding_window", 0) or 0)
    if swa and swa < ctx:
        swa_layers = layers * 5 // 6
        full_layers = layers - swa_layers
        tokens = swa_layers * swa + full_layers * ctx
    else:
        tokens = layers * ctx

    elems = tokens * kv_heads * (key_len + value_len)
    return elems * bytes_per_elem / MIB


def file_estimate_mb(path: Path, compute_mib: float = 0.0) -> float:
    """Weights file plus a flat backend allowance. A missing file has no estimate."""
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.stat().st_size / MIB + compute_mib


def gguf_estimate_mb(
    path: Path, ctx: int = 0, kv_bytes_per_elem: float = 2.0, compute_mib: float = COMPUTE_ALLOWANCE_MIB
) -> float:
    """Weights file size plus KV cache from GGUF metadata plus a flat compute allowance."""
    if not path.is_file():
        raise FileNotFoundError(path)
    try:
        meta = read_metadata(path)
    except (OSError, ValueError):
        meta = {}
    kv = _kv_cache_mib(meta, ctx, kv_bytes_per_elem) if ctx else 0.0
    return file_estimate_mb(path, compute_mib=compute_mib) + kv


def gguf_cpu_moe_estimate_mb(
    path: Path, ctx: int, n_cpu_moe: int, kv_bytes_per_elem: float = 1.0, compute_mib: float = COMPUTE_ALLOWANCE_MIB
) -> float:
    """GGUF weights minus the first n_cpu_moe expert layers on CPU, plus KV and compute."""
    if not path.is_file():
        raise FileNotFoundError(path)
    inspection = inspect_metadata(path, tensor_index=True)
    total = path.stat().st_size
    items = sorted(
        ((int(item["offset"]), str(item["name"])) for item in inspection["tensor_index"] or []),
        key=lambda item: item[0],
    )
    cpu_bytes = 0
    for index, (offset, name) in enumerate(items):
        end = items[index + 1][0] if index + 1 < len(items) else total
        match = re.match(r"blk\.(\d+)\.", name)
        if match and "_exps." in name and int(match.group(1)) < n_cpu_moe:
            cpu_bytes += max(0, end - offset)
    kv = _kv_cache_mib(inspection["metadata"], ctx, kv_bytes_per_elem) if ctx else 0.0
    return (total - cpu_bytes) / MIB + kv + compute_mib


def model_vram_estimate_mb(category: str, path: Path) -> float | None:
    """Estimate one catalog row's VRAM from its category and local file."""
    if not path.is_file():
        return None
    try:
        if category in ("llm-chat", "llm-multilingual"):
            value = gguf_estimate_mb(path, contexts.PRACTICE, kv_bytes_per_elem=1.0)
        elif category == "llm-coding":
            value = gguf_estimate_mb(path, contexts.QUICK, kv_bytes_per_elem=1.0)
        elif category == "embedding":
            value = gguf_estimate_mb(path, 4096, kv_bytes_per_elem=2.0)
        elif category in ("asr", "tts", "tts-multilingual"):
            value = (
                gguf_estimate_mb(path, 0, compute_mib=512.0)
                if path.suffix.lower() == ".gguf"
                else file_estimate_mb(path)
            )
        else:
            value = file_estimate_mb(path)
    except (OSError, ValueError):
        return None
    return round(value, 1)


def _measured_vram_path() -> Path:
    return project_cfg.component("speech/asr/shared").state_dir / "vram_measurements.json"


def _measurement_framework(stage: str) -> str:
    return {"llm": "llamacpp", "image": "sdcpp", "tts": "audiocpp", "asr": "audiocpp", "video": "comfyui"}.get(
        stage, "unknown"
    )


def _empty_record() -> Record:
    return {
        "load_mb": None,
        "load_metric": None,
        "load_samples": None,
        "load_source": None,
        "generate_peak_mb": None,
        "generate_metric": None,
        "generate_samples": None,
        "generate_source": None,
        "framework_version": None,
        "updated": None,
    }


def _normalize_framework(framework: str, stage: str = "") -> tuple[str, str]:
    if framework in ("sdcpp-vulkan", "sdcpp-rocm"):
        name, build = framework.split("-", 1)
        return name, build
    if framework in ("", "unknown"):
        framework = _measurement_framework(stage)
    return framework, framework_identity.framework_build(framework)


def _legacy_records(payload: dict[str, Any]) -> ModelRecords:
    records: ModelRecords = {}
    for model_id, value in payload.items():
        if not isinstance(value, dict):
            continue
        stage = str(value.get("stage", ""))
        amount = value.get("vram_mb")
        if not isinstance(amount, (int, float)) or isinstance(amount, bool):
            continue
        framework, build = _normalize_framework(_measurement_framework(stage))
        entry = _empty_record()
        entry.update(
            load_mb=round(float(amount), 1),
            load_metric="adapter_delta",
            load_samples=1,
            load_source="legacy",
            framework_version=framework_identity.framework_version(framework, build),
        )
        records.setdefault(str(model_id), {}).setdefault(framework, {}).setdefault(build, {})[stage] = entry
    return records


def _merge_record(
    normalized: ModelRecords, model_id: str, framework: str, build: str, stage: str, entry: dict[str, Any]
) -> None:
    name, selected_build = _normalize_framework(framework, stage)
    if build not in ("", "unknown"):
        selected_build = build
    record = _empty_record()
    record.update({key: entry.get(key) for key in record if key in entry})
    if not record.get("framework_version"):
        record["framework_version"] = framework_identity.framework_version(name, selected_build)
    stages = normalized.setdefault(model_id, {}).setdefault(name, {}).setdefault(selected_build, {})
    current = stages.get(stage)
    if current is None:
        stages[stage] = record
        return
    newer, older = (
        (record, current) if (record.get("updated") or "") >= (current.get("updated") or "") else (current, record)
    )
    for key, value in older.items():
        if newer.get(key) is None and value is not None:
            newer[key] = value
    stages[stage] = newer


def _iter_entries(records: dict[str, Any]) -> Iterator[tuple[str, str, str, str, dict[str, Any]]]:
    for model_id, frameworks in records.items():
        if not isinstance(frameworks, dict):
            continue
        for framework, builds in frameworks.items():
            if not isinstance(builds, dict):
                continue
            for build, stages in builds.items():
                if not isinstance(stages, dict):
                    continue
                for stage, entry in stages.items():
                    if isinstance(entry, dict):
                        yield str(model_id), str(framework), str(build), str(stage), entry


def _normalize_records(records: dict[str, Any]) -> ModelRecords:
    normalized: ModelRecords = {}
    for model_id, framework, build, stage, entry in _iter_entries(records):
        _merge_record(normalized, model_id, framework, build, stage, entry)
    return normalized


def _read_records(path: Path | None = None) -> ModelRecords:
    source = _measured_vram_path() if path is None else path
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    if payload.get("schema") in (2, 3) and isinstance(payload.get("records"), dict):
        return _normalize_records(payload["records"])
    return _legacy_records(payload)


def _write_records(path: Path | None, records: ModelRecords) -> None:
    target = _measured_vram_path() if path is None else path
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"schema": 3, "records": records}, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def read_vram_measurements(path: Path | None = None) -> list[dict[str, Any]]:
    """Every measured model, framework, build and stage row with load and generation fields."""
    rows: list[dict[str, Any]] = []
    for model_id, framework, build, stage, entry in _iter_entries(_read_records(path)):
        row = {"model_id": model_id, "framework": framework, "build": build, "stage": stage, **_empty_record()}
        row.update({key: entry.get(key) for key in row if key in entry})
        if row["load_mb"] is not None or row["generate_peak_mb"] is not None:
            rows.append(row)
    return sorted(rows, key=lambda row: (row["model_id"], row["framework"], row["build"], row["stage"]))


def read_measured_vram(path: Path | None = None) -> dict[str, float]:
    """Catalog id to latest measured load VRAM in MiB."""
    latest: dict[str, tuple[float, str]] = {}
    for row in read_vram_measurements(path):
        load_mb = row["load_mb"]
        if load_mb is None:
            continue
        updated = str(row.get("updated") or "")
        current = latest.get(row["model_id"])
        if current is None or updated >= current[1]:
            latest[row["model_id"]] = (float(load_mb), updated)
    return {model_id: value for model_id, (value, _updated) in latest.items()}


def _entry_for(records: ModelRecords, model_id: str, framework: str, build: str, stage: str) -> Record:
    entry = (
        records.setdefault(model_id, {})
        .setdefault(framework, {})
        .setdefault(build, {})
        .setdefault(stage, _empty_record())
    )
    if not isinstance(entry, dict):
        entry = _empty_record()
        records[model_id][framework][build][stage] = entry
    return entry


def record_measured_vram(
    model_id: str,
    vram_mb: float,
    stage: str = "",
    *,
    path: Path | None = None,
    framework: str = "",
    build: str = "",
    framework_version: str = "",
    metric: str = "adapter_delta",
    samples: int = 1,
    source: str = "",
) -> None:
    """Keep the latest measured load VRAM for one model, framework and build."""
    selected_framework = framework or _measurement_framework(stage)
    selected_build = build or framework_identity.framework_build(selected_framework)
    selected_version = framework_version or framework_identity.framework_version(selected_framework, selected_build)
    records = _read_records(path)
    entry = _entry_for(records, model_id, selected_framework, selected_build, stage)
    entry.update(
        load_mb=round(float(vram_mb), 1),
        load_metric=metric,
        load_samples=samples,
        load_source=source,
        framework_version=selected_version,
        updated=_timestamp(),
    )
    _write_records(path, records)


def record_generation_vram(
    model_id: str,
    framework: str,
    stage: str,
    vram_mb: float,
    *,
    path: Path | None = None,
    build: str = "",
    framework_version: str = "",
    metric: str = "process_peak",
    samples: int = 1,
    source: str = "",
) -> None:
    """Keep the latest measured generation peak VRAM for one model, framework and build."""
    selected_build = build or framework_identity.framework_build(framework)
    selected_version = framework_version or framework_identity.framework_version(framework, selected_build)
    records = _read_records(path)
    entry = _entry_for(records, model_id, framework, selected_build, stage)
    entry.update(
        generate_peak_mb=round(float(vram_mb), 1),
        generate_metric=metric,
        generate_samples=samples,
        generate_source=source,
        framework_version=selected_version,
        updated=_timestamp(),
    )
    _write_records(path, records)


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
