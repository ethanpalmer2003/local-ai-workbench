"""Static VRAM estimates from model files and GGUF metadata. Never loads weights."""

import json
import re
from pathlib import Path
from typing import Any

from scripts.config import project_config as project_cfg
from scripts.config.models.gguf_metadata import inspect_metadata, read_metadata
from scripts.config.shared import contexts

MIB = 1024 * 1024
COMPUTE_ALLOWANCE_MIB = 400.0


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
    return project_cfg.component("asr/shared").state_dir / "vram_measurements.json"


def read_measured_vram(path: Path | None = None) -> dict[str, float]:
    """Catalog id to last measured load VRAM in MiB."""
    source = _measured_vram_path() if path is None else path
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    measured: dict[str, float] = {}
    for model_id, value in payload.items():
        entry = value.get("vram_mb") if isinstance(value, dict) else value
        if isinstance(entry, (int, float)) and not isinstance(entry, bool):
            measured[str(model_id)] = round(float(entry), 1)
    return measured


def record_measured_vram(model_id: str, vram_mb: float, stage: str = "", *, path: Path | None = None) -> None:
    """Keep the latest measured load VRAM for one catalog model."""
    target = _measured_vram_path() if path is None else path
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload[model_id] = {"vram_mb": round(float(vram_mb), 1), "stage": stage}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(target)
