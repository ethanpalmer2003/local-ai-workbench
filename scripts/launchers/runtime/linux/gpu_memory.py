"""Linux GPU memory snapshots from ROCm command-line tools, or amdgpu sysfs counters."""

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path

from scripts.launchers.runtime import gpu_memory as common
from scripts.shared.platform.gpu_memory_types import GpuAdapterCounter, GpuMemorySnapshot, GpuProcessUsage

SYSFS_DRM = Path("/sys/class/drm")

__all__ = [
    "ADAPTER_COUNTER_SOURCE",
    "PROCESS_COUNTER_SOURCE",
    "adapter_counter",
    "adapter_gpu_memory_snapshot",
    "gpu_memory_snapshot",
    "gpu_process_usage",
    "parse_adapter_counter",
    "parse_process_counter",
    "rocm_snapshot",
    "sysfs_snapshot",
]


def _memory_value(data: Mapping[str, object], *names: str) -> float | None:
    for name in names:
        value = data.get(name)
        if isinstance(value, (int, float, str)):
            try:
                return float(value) / (1024 * 1024)
            except ValueError:
                pass
    return None


def _find_vram(value: object) -> float | None:
    """Depth-first search for the first VRAM figure in amd-smi JSON."""
    if isinstance(value, dict):
        normalized = {str(key).lower(): child for key, child in value.items()}
        memory = normalized.get("memory_usage", normalized)
        if isinstance(memory, dict):
            memory = {str(key).lower(): child for key, child in memory.items()}
            memory = memory.get("vram_mem", memory.get("vram", memory.get("vram_memory")))
        if (parsed := common.parse_memory_mb(memory)) is not None:
            return parsed
        for child in value.values():
            if (parsed := _find_vram(child)) is not None:
                return parsed
    elif isinstance(value, list):
        for child in value:
            if (parsed := _find_vram(child)) is not None:
                return parsed
    return None


def _get_rocm_memory() -> tuple[float, float | None] | None:
    try:
        result = subprocess.run(
            ["rocm-smi", "--showmeminfo", "vram", "--json"],
            capture_output=True,
            text=True,
            timeout=common.GPU_SETTINGS.query_timeout_s,
            check=False,
        )
        data = json.loads(result.stdout)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        used_mb = total_mb = 0.0
        found_total = False
        for gpu in data.values():
            if not isinstance(gpu, dict):
                continue
            used = _memory_value(gpu, "VRAM Total Used Memory (B)")
            total = _memory_value(gpu, "VRAM Total Memory (B)", "VRAM Total Memory")
            if used is not None:
                used_mb += used
            if total is not None:
                total_mb += total
                found_total = True
        return used_mb, total_mb if found_total else None
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def _amd_smi_json(arguments: list[str]) -> object | None:
    try:
        result = subprocess.run(
            ["amd-smi", *arguments],
            capture_output=True,
            text=True,
            timeout=common.GPU_SETTINGS.query_timeout_s,
            check=False,
        )
        return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _get_process_vram(pid: int) -> float | None:
    data = _amd_smi_json(["process", "--pid", str(pid), "--general", "--json"])
    return None if data is None else _find_vram(data)


def _sysfs_cards() -> list[tuple[str, float, float]]:
    """Every amdgpu card exposing VRAM counters as (card name, used MB, total MB)."""
    cards: list[tuple[str, float, float]] = []
    for card in sorted(SYSFS_DRM.glob("card[0-9]*")):
        device = card / "device"
        try:
            total_bytes = int((device / "mem_info_vram_total").read_text().strip())
            used_bytes = int((device / "mem_info_vram_used").read_text().strip())
        except (OSError, ValueError):
            continue
        if total_bytes > 0:
            cards.append((card.name, used_bytes / 1024**2, total_bytes / 1024**2))
    return cards


def _sysfs_memory() -> tuple[float, float, str] | None:
    """The largest amdgpu card's used and total VRAM, or None when no sysfs counters exist."""
    cards = _sysfs_cards()
    if not cards:
        return None
    name, used_mb, total_mb = max(cards, key=lambda card: card[2])
    return used_mb, total_mb, name


def sysfs_snapshot() -> GpuMemorySnapshot | None:
    """Adapter-only snapshot from the amdgpu sysfs counters, without ROCm installed."""
    memory = _sysfs_memory()
    if memory is None:
        return None
    used_mb, total_mb, adapter_id = memory
    return GpuMemorySnapshot(used_mb=used_mb, total_mb=total_mb, process_used_mb=None, adapter_id=adapter_id)


def rocm_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    """Read system ROCm VRAM usage and optional per-process usage, or the amdgpu sysfs counters."""
    memory = _get_rocm_memory()
    if memory is None:
        return sysfs_snapshot()
    used_mb, total_mb = memory
    return GpuMemorySnapshot(used_mb, total_mb, _get_process_vram(pid) if pid is not None else None)


def gpu_memory_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    """Linux snapshot path."""
    return rocm_snapshot(pid)


def _process_vram_rows(value: object) -> list[GpuProcessUsage]:
    rows: list[GpuProcessUsage] = []
    if isinstance(value, dict):
        lowered = {str(key).lower(): child for key, child in value.items()}
        pid = lowered.get("pid", lowered.get("process_id"))
        if isinstance(pid, int) and pid > 0:
            vram = _find_vram(value)
            if vram is not None and vram > 0:
                rows.append({"pid": pid, "used_mb": round(vram, 1), "adapter_id": "rocm"})
        for child in value.values():
            rows.extend(_process_vram_rows(child))
    elif isinstance(value, list):
        for child in value:
            rows.extend(_process_vram_rows(child))
    return rows


def gpu_process_usage() -> list[GpuProcessUsage]:
    """Best-effort per-process VRAM rows from amd-smi."""
    data = _amd_smi_json(["process", "--json"])
    if data is None:
        return []
    rows: dict[int, GpuProcessUsage] = {}
    for row in _process_vram_rows(data):
        pid = row["pid"]
        existing = rows.get(pid)
        if existing is None:
            rows[pid] = row
        else:
            existing["used_mb"] = round(existing["used_mb"] + row["used_mb"], 1)
    return sorted(rows.values(), key=lambda item: item["used_mb"], reverse=True)


def adapter_counter() -> GpuAdapterCounter:
    """Linux has no persistent performance-counter adapter sampler."""
    raise RuntimeError("Persistent adapter counter sampling is unavailable on this target")


def parse_adapter_counter(counter: GpuAdapterCounter) -> GpuMemorySnapshot | None:
    """Linux has no persistent adapter counter to parse."""
    del counter
    return None


def parse_process_counter(counter: GpuAdapterCounter, pid: int) -> GpuMemorySnapshot | None:
    """Linux has no persistent process counter to parse."""
    del counter, pid
    return None


def adapter_gpu_memory_snapshot() -> GpuMemorySnapshot | None:
    """Linux has no adapter-only persistent counter snapshot."""
    return None


ADAPTER_COUNTER_SOURCE = "persistent adapter counter"
PROCESS_COUNTER_SOURCE = "persistent process counter"
