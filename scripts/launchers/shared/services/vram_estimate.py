"""Static VRAM estimates from model files and GGUF metadata. Never loads weights."""

from pathlib import Path
from typing import Any

from scripts.config.models.gguf_metadata import read_metadata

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

    swa = int(meta.get(f"{arch}.attention.sliding_window", 0) or 0)
    if swa and swa < ctx:
        swa_layers = layers * 5 // 6
        full_layers = layers - swa_layers
        tokens = swa_layers * swa + full_layers * ctx
    else:
        tokens = layers * ctx

    elems = tokens * kv_heads * (key_len + value_len)
    return elems * bytes_per_elem / MIB


def file_estimate_mb(path: Path, *, compute_mib: float = 0.0) -> float:
    """Weights file plus a flat backend allowance. A missing file has no estimate."""
    if not path.is_file():
        raise FileNotFoundError(path)
    return path.stat().st_size / MIB + compute_mib


def gguf_estimate_mb(
    path: Path, ctx: int = 0, *, kv_bytes_per_elem: float = 2.0, compute_mib: float = COMPUTE_ALLOWANCE_MIB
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
