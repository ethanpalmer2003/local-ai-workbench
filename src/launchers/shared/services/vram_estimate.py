"""Static VRAM estimates from model files and GGUF metadata. Never loads weights."""

import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.config import project_config as project_cfg
from src.config.models.gguf_metadata import inspect_metadata
from src.config.shared import contexts
from src.config.shared.framework_defaults import DEFAULT_FRAMEWORKS
from src.launchers.runtime.resources import resource_snapshot
from src.launchers.shared.services import framework_identity
from src.launchers.shared.services.service_lifecycle import STAGE_CATEGORIES
from src.shared.platform import api as platform_api

MIB = 1024 * 1024
COMPUTE_ALLOWANCE_MIB = 400.0
PLAN_COMPUTE_MIB = 512.0
PLAN_RUNTIME_MIB = 256.0
PLAN_HOST_MIB = 256.0
TABLE_PLACEMENTS = ("ssd", "ram", "vram")
Q8_0_BYTES_PER_ELEMENT = 34 / 32
RS_REPLAY_TOKENS = 2
QUANT_BITS_PER_WEIGHT: dict[str, float] = {
    "IQ2_XXS": 2.06,
    "IQ2_XS": 2.31,
    "Q2_K": 2.63,
    "IQ2_M": 2.7,
    "IQ3_XXS": 3.06,
    "Q3_K_S": 3.5,
    "IQ3_M": 3.66,
    "Q3_K_M": 3.91,
    "Q4_K_S": 4.58,
    "Q4_K_M": 4.85,
    "Q5_K_M": 5.69,
    "Q6_K": 6.59,
    "Q8_0": 8.5,
}
Record = dict[str, Any]
StageRecords = dict[str, Record]
BuildRecords = dict[str, StageRecords]
FrameworkRecords = dict[str, BuildRecords]
ModelRecords = dict[str, FrameworkRecords]


@dataclass(frozen=True)
class AttentionLayout:
    """Layer geometry for an uninstalled architecture's KV cache estimate."""

    full_layers: int = 0
    full_kv_heads: int = 0
    full_head_dim: int = 0
    sliding_layers: int = 0
    sliding_window: int = 0
    sliding_kv_heads: int = 0
    sliding_head_dim: int = 0
    mla_layers: int = 0
    mla_kv_rank: int = 0
    mla_rope_len: int = 0
    indexer_layers: int = 0
    indexer_head_dim: int = 0
    recurrent_state_mib: float = 0.0


def kv_cache_mib_for_layout(
    layout: AttentionLayout, context: int, bytes_per_elem: float = Q8_0_BYTES_PER_ELEMENT
) -> float:
    """KV cache MiB from explicit full, sliding-window, MLA, indexer and recurrent state."""
    full = context * layout.full_layers * layout.full_kv_heads * 2 * layout.full_head_dim
    sliding = (
        min(context, layout.sliding_window)
        * layout.sliding_layers
        * layout.sliding_kv_heads
        * 2
        * layout.sliding_head_dim
    )
    mla = context * layout.mla_layers * (layout.mla_kv_rank + layout.mla_rope_len)
    indexer = context * layout.indexer_layers * layout.indexer_head_dim
    return (full + sliding + mla + indexer) * bytes_per_elem / MIB + layout.recurrent_state_mib


def _quant_weight_bytes(params_billions: float, bits_per_weight: float) -> int:
    """Approximate GGUF weight bytes from parameter billions and quant bits per weight."""
    return round(params_billions * 1_000_000_000 * bits_per_weight / 8)


def largest_fitting_quant(main_params_b: float, kv_bytes: float, budget_bytes: float) -> tuple[str, int] | None:
    """Largest typical GGUF quant whose weights plus KV fit the budget."""
    chosen: tuple[str, int] | None = None
    ordered = sorted(QUANT_BITS_PER_WEIGHT.items(), key=lambda item: item[1])
    for name, bits in ordered:
        weight_bytes = _quant_weight_bytes(main_params_b, bits)
        if weight_bytes + kv_bytes <= budget_bytes:
            chosen = (name, weight_bytes)
    return chosen


def _meta_int(meta: dict[str, Any], key: str, default: int = 0) -> int:
    value = meta.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value)


def _recurrent_state_mib(meta: dict[str, Any], arch: str, recurrent_layers: int) -> float:
    """llama.cpp recurrent-state cache: one state per recurrent layer plus rollback snapshots."""
    if recurrent_layers <= 0:
        return 0.0
    conv = _meta_int(meta, f"{arch}.ssm.conv_kernel")
    inner = _meta_int(meta, f"{arch}.ssm.inner_size")
    state = _meta_int(meta, f"{arch}.ssm.state_size")
    groups = _meta_int(meta, f"{arch}.ssm.group_count")
    dt_rank = _meta_int(meta, f"{arch}.ssm.time_step_rank")
    if conv <= 1 or inner <= 0 or state <= 0 or groups <= 0:
        return 0.0
    pending_tokens = RS_REPLAY_TOKENS + 1
    conv_cols = conv - 1
    conv_dim = conv_cols * (inner + 2 * groups * state)
    conv_replay = (conv_dim // conv_cols) * (conv_cols + pending_tokens)
    state_dim = state * inner
    pending_dim = state * groups * pending_tokens + inner * pending_tokens + dt_rank * 2 * pending_tokens
    bytes_total = (conv_replay + state_dim + pending_dim) * 4 * recurrent_layers
    ple_layers = meta.get(f"{arch}.ple.layers")
    ple_kernel = _meta_int(meta, f"{arch}.ple.conv_kernel")
    ple_ngram = _meta_int(meta, f"{arch}.ple.ngram_size")
    hc_mult = _meta_int(meta, f"{arch}.hyper_connection.count")
    n_embd = _meta_int(meta, f"{arch}.embedding_length")
    if isinstance(ple_layers, (list, tuple)) and ple_kernel > 1 and ple_ngram and hc_mult and n_embd:
        ple_dim = (ple_kernel - 1) * ple_ngram * hc_mult * n_embd
        ple_window = (ple_kernel - 1) * ple_ngram
        ple_replay = ple_dim // ple_window * (ple_window + pending_tokens)
        bytes_total += len(ple_layers) * ple_replay * 4
    return bytes_total / MIB


def _attention_layout_from_metadata(meta: dict[str, Any]) -> AttentionLayout:
    """Build the attention/recurrent cache layout from GGUF metadata."""
    arch = str(meta.get("general.architecture", "llama"))
    block_count = _meta_int(meta, f"{arch}.block_count")
    kv_heads = _meta_int(meta, f"{arch}.attention.head_count_kv", _meta_int(meta, f"{arch}.attention.head_count"))
    key_len = _meta_int(meta, f"{arch}.attention.key_length")
    value_len = _meta_int(meta, f"{arch}.attention.value_length")
    if not (block_count and kv_heads and key_len and value_len):
        return AttentionLayout()
    nextn = min(_meta_int(meta, f"{arch}.nextn_predict_layers"), block_count)
    main_layers = max(1, block_count - nextn)
    interval = _meta_int(meta, f"{arch}.full_attention_interval")
    flags = meta.get(f"{arch}.attention.recurrent_layers")
    if isinstance(flags, (list, tuple)):
        recurrent_layers = sum(1 for flag in flags[:main_layers] if flag)
        attention_layers = max(1, main_layers - recurrent_layers)
    else:
        recurrent_layers = 0
        attention_layers = max(1, main_layers // interval) if interval > 1 else main_layers
    head_dim = (key_len + value_len) // 2
    swa = _meta_int(meta, f"{arch}.attention.sliding_window")
    pattern = meta.get(f"{arch}.attention.sliding_window_pattern")
    if swa > 0 and isinstance(pattern, (list, tuple)) and pattern:
        flags = pattern[:main_layers]
        if isinstance(meta.get(f"{arch}.attention.recurrent_layers"), (list, tuple)):
            recurrent = meta[f"{arch}.attention.recurrent_layers"]
            flags = [flag for index, flag in enumerate(flags) if index < len(recurrent) and not recurrent[index]]
        sliding_layers = sum(1 for flag in flags if flag)
        full_layers = max(0, attention_layers - sliding_layers)
    elif swa > 0:
        sliding_layers = attention_layers * 5 // 6
        full_layers = attention_layers - sliding_layers
    else:
        sliding_layers = 0
        full_layers = attention_layers
    indexer_key = _meta_int(meta, f"{arch}.attention.indexer.key_length")
    indexer_heads = _meta_int(meta, f"{arch}.attention.indexer.head_count")
    indexer_layers = 0
    indexer_head_dim = 0
    if indexer_key > 0 and indexer_heads > 0:
        compress = meta.get(f"{arch}.attention.compress_ratios")
        kpool = max((int(v) for v in compress if int(v) > 1), default=0) if isinstance(compress, (list, tuple)) else 0
        if kpool <= 0:
            kpool = _meta_int(meta, f"{arch}.attention.indexer.kpool")
        indexer_layers = attention_layers
        indexer_head_dim = indexer_key * (2 if kpool > 1 else 1)
    return AttentionLayout(
        full_layers=full_layers,
        full_kv_heads=kv_heads,
        full_head_dim=head_dim,
        sliding_layers=sliding_layers,
        sliding_window=swa,
        sliding_kv_heads=kv_heads if sliding_layers else 0,
        sliding_head_dim=head_dim if sliding_layers else 0,
        indexer_layers=indexer_layers,
        indexer_head_dim=indexer_head_dim,
        recurrent_state_mib=_recurrent_state_mib(meta, arch, recurrent_layers),
    )


def _kv_cache_mib(meta: dict[str, Any], ctx: int, bytes_per_elem: float) -> float:
    """KV, indexer and recurrent cache MiB from GGUF metadata."""
    return kv_cache_mib_for_layout(_attention_layout_from_metadata(meta), ctx, bytes_per_elem)


def _token_embedding_bytes(index: list[dict[str, Any]], total: int) -> int:
    """Return bytes of token_embd tensors, which llama.cpp keeps in system RAM."""
    ordered = sorted(index, key=lambda item: int(item["offset"]))
    embedding = 0
    for position, item in enumerate(ordered):
        if not str(item["name"]).startswith("token_embd."):
            continue
        start = int(item["offset"])
        end = int(ordered[position + 1]["offset"]) if position + 1 < len(ordered) else total
        embedding += max(0, end - start)
    return embedding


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
    total = path.stat().st_size
    try:
        inspection = inspect_metadata(path, tensor_index=True)
        meta = inspection["metadata"]
        embedding = _token_embedding_bytes(inspection["tensor_index"] or [], total)
    except (OSError, ValueError):
        meta = {}
        embedding = 0
    kv = _kv_cache_mib(meta, ctx, kv_bytes_per_elem) if ctx else 0.0
    return (total - embedding) / MIB + compute_mib + kv


def gguf_cpu_moe_estimate_mb(
    path: Path,
    ctx: int,
    n_cpu_moe: int,
    kv_bytes_per_elem: float = Q8_0_BYTES_PER_ELEMENT,
    compute_mib: float = COMPUTE_ALLOWANCE_MIB,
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
    embedding = _token_embedding_bytes(inspection["tensor_index"] or [], total)
    kv = _kv_cache_mib(inspection["metadata"], ctx, kv_bytes_per_elem) if ctx else 0.0
    return (total - cpu_bytes - embedding) / MIB + kv + compute_mib


@dataclass(frozen=True)
class ModelLayout:
    """Weights split into MoE expert layers and everything that always runs on the GPU."""

    total_bytes: int
    expert_bytes_by_layer: dict[int, int]
    non_expert_bytes: int
    blocks: int
    metadata: dict[str, Any] = field(repr=False)
    file_name: str = ""
    token_embedding_bytes: int = 0

    @property
    def is_moe(self) -> bool:
        return bool(self.expert_bytes_by_layer)


@dataclass(frozen=True)
class MemoryPlan:
    """SSD, VRAM and RAM needs for one placement choice."""

    kind: str
    ssd_bytes: int
    max_vram_bytes: int
    min_vram_bytes: int
    ram_bytes: int
    weights_vram_bytes: int
    min_weight_bytes: int
    cpu_expert_bytes: int
    token_embedding_bytes: int
    kv_bytes: int
    compute_bytes: int
    runtime_bytes: int
    host_bytes: int
    table_bytes: int
    table_placement: str
    blocks: int
    n_cpu_moe: int
    context: int


def inspect_model_layout(path: Path) -> ModelLayout:
    """Classify GGUF tensors into expert layers and non-expert weights, without loading data."""
    if not path.is_file():
        raise FileNotFoundError(path)
    inspection = inspect_metadata(path, tensor_index=True)
    total = path.stat().st_size
    index = sorted(inspection["tensor_index"] or [], key=lambda item: int(item["offset"]))
    expert_layers: dict[int, int] = {}
    blocks = 0
    token_embedding = 0
    for position, item in enumerate(index):
        offset = int(item["offset"])
        end = int(index[position + 1]["offset"]) if position + 1 < len(index) else total
        size = max(0, end - offset)
        name = str(item["name"])
        if name.startswith("token_embd."):
            token_embedding += size
        match = re.match(r"blk\.(\d+)\.", name)
        if match is None:
            continue
        layer = int(match.group(1))
        blocks = max(blocks, layer + 1)
        if "_exps." in name:
            expert_layers[layer] = expert_layers.get(layer, 0) + size
    if not expert_layers and blocks == 0:
        raise ValueError(f"{path.name}: no blk.N tensors; point at the main model, not a side table")
    return ModelLayout(
        total_bytes=total,
        expert_bytes_by_layer=dict(sorted(expert_layers.items())),
        non_expert_bytes=total - sum(expert_layers.values()),
        blocks=blocks,
        metadata=inspection["metadata"],
        file_name=path.name,
        token_embedding_bytes=token_embedding,
    )


def scale_model_layout(layout: ModelLayout, total_bytes: int) -> ModelLayout:
    """Resize a reference layout proportionally for an uninstalled quant of the same architecture."""
    if total_bytes <= 0:
        raise ValueError("model size must be positive")
    ratio = total_bytes / layout.total_bytes
    experts = {layer: round(size * ratio) for layer, size in layout.expert_bytes_by_layer.items()}
    return replace(
        layout,
        total_bytes=total_bytes,
        expert_bytes_by_layer=experts,
        non_expert_bytes=total_bytes - sum(experts.values()),
        token_embedding_bytes=round(layout.token_embedding_bytes * ratio),
    )


def plan_model_memory(
    layout: ModelLayout,
    *,
    context: int,
    kv_bytes_per_elem: float = Q8_0_BYTES_PER_ELEMENT,
    n_cpu_moe: int = 0,
    table_bytes: int = 0,
    table_placement: str = "ssd",
    compute_mib: float = PLAN_COMPUTE_MIB,
    runtime_mib: float = PLAN_RUNTIME_MIB,
    host_mib: float = PLAN_HOST_MIB,
) -> MemoryPlan:
    """Place MoE expert layers, the n-gram table and runtime buffers for one memory plan."""
    if table_placement not in TABLE_PLACEMENTS:
        raise ValueError(f"table placement must be one of {', '.join(TABLE_PLACEMENTS)}")
    if n_cpu_moe < 0:
        raise ValueError("n_cpu_moe cannot be negative")
    if not layout.is_moe and n_cpu_moe:
        raise ValueError("dense model has no expert layers to move to CPU")
    if n_cpu_moe > layout.blocks:
        raise ValueError(f"n_cpu_moe {n_cpu_moe} exceeds {layout.blocks} blocks")
    cpu_experts = sum(size for layer, size in layout.expert_bytes_by_layer.items() if layer < n_cpu_moe)
    gpu_experts = sum(size for layer, size in layout.expert_bytes_by_layer.items() if layer >= n_cpu_moe)
    embedding = min(layout.token_embedding_bytes, layout.total_bytes)
    weights_vram = layout.total_bytes - embedding - cpu_experts
    kv_bytes = round(_kv_cache_mib(layout.metadata, context, kv_bytes_per_elem) * MIB) if context else 0
    compute_bytes = round(compute_mib * MIB)
    runtime_bytes = round(runtime_mib * MIB)
    host_bytes = round(host_mib * MIB)
    arch = str(layout.metadata.get("general.architecture", ""))
    used = int(layout.metadata.get(f"{arch}.expert_used_count", 0) or 0)
    total_experts = int(layout.metadata.get(f"{arch}.expert_count", 0) or 0)
    active = round(gpu_experts * used / total_experts) if layout.is_moe and used and total_experts else 0
    min_weights = weights_vram - gpu_experts + active if layout.is_moe else weights_vram
    max_vram = weights_vram + kv_bytes + compute_bytes + runtime_bytes
    min_vram = min_weights + kv_bytes + compute_bytes + runtime_bytes
    ram = cpu_experts + embedding + host_bytes
    if table_placement == "vram":
        max_vram += table_bytes
        min_vram += table_bytes
    elif table_placement == "ram":
        ram += table_bytes
    return MemoryPlan(
        kind="moe" if layout.is_moe else "dense",
        ssd_bytes=layout.total_bytes + table_bytes,
        max_vram_bytes=max_vram,
        min_vram_bytes=min_vram,
        ram_bytes=ram,
        weights_vram_bytes=weights_vram,
        min_weight_bytes=min_weights,
        cpu_expert_bytes=cpu_experts,
        token_embedding_bytes=embedding,
        kv_bytes=kv_bytes,
        compute_bytes=compute_bytes,
        runtime_bytes=runtime_bytes,
        host_bytes=host_bytes,
        table_bytes=table_bytes,
        table_placement=table_placement,
        blocks=layout.blocks,
        n_cpu_moe=n_cpu_moe,
        context=context,
    )


def fit_vram_plan(
    layout: ModelLayout,
    *,
    context: int,
    vram_bytes: int,
    kv_bytes_per_elem: float = Q8_0_BYTES_PER_ELEMENT,
    table_bytes: int = 0,
    table_placement: str = "ssd",
    compute_mib: float = PLAN_COMPUTE_MIB,
    runtime_mib: float = PLAN_RUNTIME_MIB,
    host_mib: float = PLAN_HOST_MIB,
) -> MemoryPlan | None:
    """Smallest n_cpu_moe whose max VRAM plan fits the byte budget."""
    if vram_bytes < 0:
        raise ValueError("vram budget cannot be negative")
    options = (0,) if not layout.is_moe else range(layout.blocks + 1)
    for n_cpu_moe in options:
        plan = plan_model_memory(
            layout,
            context=context,
            kv_bytes_per_elem=kv_bytes_per_elem,
            n_cpu_moe=n_cpu_moe,
            table_bytes=table_bytes,
            table_placement=table_placement,
            compute_mib=compute_mib,
            runtime_mib=runtime_mib,
            host_mib=host_mib,
        )
        if plan.max_vram_bytes <= vram_bytes:
            return plan
    return None


def model_vram_estimate_mb(category: str, path: Path) -> float | None:
    """Estimate one catalog row's VRAM from its category and local file."""
    if not path.is_file():
        return None
    try:
        context = contexts.model_context(category)
        if context is not None:
            value = gguf_estimate_mb(path, context, kv_bytes_per_elem=Q8_0_BYTES_PER_ELEMENT)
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


def _measured_vram_dir() -> Path:
    return project_cfg.BENCHMARK_OUTPUT_DIR / "vram-measurements"


def _measured_vram_path() -> Path:
    return _measured_vram_dir() / f"{platform_api.TARGET}.json"


def _measurement_sources(path: Path | None = None) -> list[tuple[Path, str]]:
    if path is not None:
        return [(path, "")]
    folder = _measured_vram_dir()
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if files:
        return [(item, item.stem if item.stem in {"windows", "linux", "macos"} else "") for item in files]
    legacy = project_cfg.component("speech/asr/shared").state_dir / "vram_measurements.json"
    return [(legacy, platform_api.TARGET)] if legacy.is_file() else []


def stage_default_framework(stage: str) -> str | None:
    """The default framework id for a measurement stage, or None for an unknown stage."""
    category = STAGE_CATEGORIES.get(stage)
    return None if category is None else DEFAULT_FRAMEWORKS.get(category)


def _measurement_framework(stage: str) -> str:
    return stage_default_framework(stage) or "unknown"


def _empty_record() -> Record:
    return {
        "metric": "process_peak",
        "process_peak_mb": None,
        "load_peak_mb": None,
        "request_peak_mb": None,
        "adapter_peak_mb": None,
        "samples": None,
        "poll_pause_s": None,
        "gpu_source": None,
        "source": None,
        "source_kind": None,
        "framework_version": None,
        "execution_context": None,
        "summary": None,
        "resources": None,
        "updated": None,
    }


def _round_mb(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(float(value), 1)
    return None


def _canonical_entry(entry: dict[str, Any]) -> Record:
    record = _empty_record()
    record.update({key: entry.get(key) for key in record if key in entry})
    if record["process_peak_mb"] is None:
        record["process_peak_mb"] = _round_mb(entry.get("generate_peak_mb"))
    if record["request_peak_mb"] is None:
        record["request_peak_mb"] = _round_mb(entry.get("generate_peak_mb"))
    if record["load_peak_mb"] is None:
        record["load_peak_mb"] = _round_mb(entry.get("load_mb"))
    if record["samples"] is None:
        samples = entry.get("generate_samples")
        record["samples"] = samples if samples is not None else entry.get("load_samples")
    if record["source"] is None:
        record["source"] = entry.get("generate_source") or entry.get("load_source")
    if not record["source_kind"] and record["source"] == "legacy":
        record["source_kind"] = "legacy"
    if "metric" not in entry:
        record["metric"] = entry.get("generate_metric") or entry.get("load_metric") or "process_peak"
    return record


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
            load_peak_mb=round(float(amount), 1),
            metric="adapter_delta",
            source="legacy",
            source_kind="legacy",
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
    record = _canonical_entry(entry)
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
    if payload.get("schema") in (2, 3, 4) and isinstance(payload.get("records"), dict):
        return _normalize_records(payload["records"])
    return _legacy_records(payload)


def _write_records(path: Path | None, records: ModelRecords) -> None:
    target = _measured_vram_path() if path is None else path
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"schema": 4, "records": records}, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)


def read_vram_measurements(path: Path | None = None) -> list[dict[str, Any]]:
    """Every measured model, framework, build and stage row with canonical VRAM fields."""
    rows: list[dict[str, Any]] = []
    for source, platform in _measurement_sources(path):
        for model_id, framework, build, stage, entry in _iter_entries(_read_records(source)):
            row = {"model_id": model_id, "framework": framework, "build": build, "stage": stage, **_empty_record()}
            row["platform"] = platform
            row.update({key: entry.get(key) for key in row if key in entry})
            if any(
                row[key] is not None
                for key in ("process_peak_mb", "load_peak_mb", "request_peak_mb", "adapter_peak_mb")
            ):
                rows.append(row)
    return sorted(
        rows, key=lambda row: (row["model_id"], row["framework"], row["build"], row["stage"], row["platform"])
    )


def read_measured_vram(path: Path | None = None) -> dict[str, float]:
    """Catalog id to latest measured process peak VRAM in MiB, falling back to load peak."""
    latest: dict[str, tuple[float, str]] = {}
    for row in read_vram_measurements(path):
        value = row["process_peak_mb"] if row["process_peak_mb"] is not None else row["load_peak_mb"]
        if value is None:
            continue
        updated = str(row.get("updated") or "")
        current = latest.get(row["model_id"])
        if current is None or updated >= current[1]:
            latest[row["model_id"]] = (float(value), updated)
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


def record_vram_measurement(
    model_id: str,
    framework: str,
    stage: str,
    summary: Mapping[str, Any] | None = None,
    *,
    load_peak_mb: float | None = None,
    request_peak_mb: float | None = None,
    process_peak_mb: float | None = None,
    adapter_peak_mb: float | None = None,
    samples: int | None = None,
    poll_pause_s: float | None = None,
    gpu_source: str | None = None,
    source: str = "",
    source_kind: str = "",
    execution_context: dict[str, Any] | None = None,
    resources: dict[str, Any] | None = None,
    path: Path | None = None,
    build: str = "",
    framework_version: str = "",
    metric: str = "process_peak",
) -> None:
    """Keep one canonical measured VRAM record with the full monitor summary and derived peaks."""
    selected_framework = framework or _measurement_framework(stage)
    selected_build = build or framework_identity.framework_build(selected_framework)
    selected_version = framework_version or framework_identity.framework_version(selected_framework, selected_build)
    if summary is not None:
        process_peak_mb = summary.get("peak_process_used_mb") if process_peak_mb is None else process_peak_mb
        adapter_peak_mb = summary.get("peak_total_used_mb") if adapter_peak_mb is None else adapter_peak_mb
        samples = summary.get("samples") if samples is None else samples
        poll_pause_s = summary.get("poll_pause_s") if poll_pause_s is None else poll_pause_s
        gpu_source = summary.get("source") if gpu_source is None else gpu_source
    if resources is None:
        resources = resource_snapshot()
    records = _read_records(path)
    entry = _entry_for(records, model_id, selected_framework, selected_build, stage)
    if _source_priority(entry.get("source_kind")) > _source_priority(source_kind):
        return
    entry.update(
        metric=metric,
        process_peak_mb=_round_mb(process_peak_mb),
        load_peak_mb=_round_mb(load_peak_mb),
        request_peak_mb=_round_mb(request_peak_mb),
        adapter_peak_mb=_round_mb(adapter_peak_mb),
        samples=samples,
        poll_pause_s=poll_pause_s,
        gpu_source=gpu_source,
        source=source or None,
        source_kind=source_kind or None,
        framework_version=selected_version,
        execution_context=execution_context,
        summary=summary,
        resources=resources,
        updated=_timestamp(),
    )
    _write_records(path, records)


SOURCE_PRIORITY = {"workbench_vram_default": 3, "workbench_vram_combination": 2}


def _source_priority(source_kind: object) -> int:
    """Higher priority probe kinds own the table row when both are present."""
    return SOURCE_PRIORITY.get(str(source_kind or ""), 0)


def _summary_peak_mb(summary: Mapping[str, Any] | None, *stages: str) -> float | None:
    """Highest sampled process peak among the named monitor stages."""
    if not isinstance(summary, dict):
        return None
    stage_peaks = summary.get("stage_peaks")
    if not isinstance(stage_peaks, dict):
        return None
    values: list[float] = []
    for stage in stages:
        row = stage_peaks.get(stage)
        if isinstance(row, dict):
            value = row.get("process_used_mb")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                values.append(float(value))
    return max(values) if values else None


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")
