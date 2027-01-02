"""Linux GPU memory snapshots from ROCm command-line tools, or amdgpu sysfs counters."""

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path

from src.launchers.runtime import gpu_memory as common
from src.shared.platform.executables import which_executable
from src.shared.platform.gpu_memory_types import GpuAdapterCounter, GpuMemorySnapshot, GpuProcessUsage

SYSFS_DRM = Path("/sys/class/drm")

__all__ = [
    "ADAPTER_COUNTER_SOURCE",
    "PROCESS_COUNTER_SOURCE",
    "adapter_counter",
    "adapter_gpu_memory_snapshot",
    "gpu_memory_snapshot",
    "gpu_process_usage",
    "igpu_memory_snapshot",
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
    if which_executable("rocm-smi") is None:
        return None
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
    if which_executable("amd-smi") is None:
        return None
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


def _fdinfo_kib(value: str) -> float:
    parts = value.split()
    if not parts:
        return 0.0
    number = float(parts[0])
    unit = parts[1].casefold() if len(parts) > 1 else "kib"
    if unit == "gib":
        return number * 1024 * 1024
    if unit == "mib":
        return number * 1024
    if unit == "b":
        return number / 1024
    return number


def _fdinfo_fields(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip()] = value.strip()
    return fields


def _card_pdev(card: str) -> str | None:
    try:
        name = (SYSFS_DRM / card / "device").resolve().name
    except OSError:
        return None
    return name if name.startswith("0000:") else None


def _primary_pdev() -> str | None:
    memory = _sysfs_memory()
    return None if memory is None else _card_pdev(memory[2])


def _fdinfo_pid_kib(fdinfo: Path, primary_pdev: str | None = None) -> float:
    seen: set[tuple[str, str]] = set()
    total = 0.0
    try:
        entries = list(fdinfo.iterdir())
    except OSError:
        return 0.0
    for entry in entries:
        try:
            fields = _fdinfo_fields(entry.read_text())
        except OSError:
            continue
        if fields.get("drm-driver") != "amdgpu":
            continue
        pdev = fields.get("drm-pdev", "")
        if primary_pdev is not None and pdev and pdev != primary_pdev:
            continue
        client = fields.get("drm-client-id", "")
        key = (pdev, client)
        if key in seen:
            continue
        seen.add(key)
        raw = fields.get("drm-resident-vram") or fields.get("drm-total-vram") or fields.get("drm-memory-vram")
        if raw:
            try:
                total += _fdinfo_kib(raw)
            except ValueError:
                continue
    return total


def _fdinfo_process_vram(proc_root: Path | None = None) -> list[GpuProcessUsage]:
    """Per-process amdgpu VRAM from DRM fdinfo when amd-smi is unavailable."""
    rows: list[GpuProcessUsage] = []
    root = Path("/proc") if proc_root is None else proc_root
    primary_pdev = _primary_pdev()
    try:
        pid_dirs = list(root.iterdir())
    except OSError:
        return []
    for pid_dir in pid_dirs:
        if not pid_dir.name.isdigit():
            continue
        kib = _fdinfo_pid_kib(pid_dir / "fdinfo", primary_pdev)
        if kib <= 0:
            continue
        rows.append({"pid": int(pid_dir.name), "used_mb": round(kib / 1024, 1), "adapter_id": "amdgpu"})
    return sorted(rows, key=lambda item: item["used_mb"], reverse=True)


def _get_process_vram(pid: int) -> float | None:
    data = _amd_smi_json(["process", "--pid", str(pid), "--general", "--json"])
    vram = None if data is None else _find_vram(data)
    if vram is not None:
        return vram
    kib = _fdinfo_pid_kib(Path("/proc") / str(pid) / "fdinfo", _primary_pdev())
    return None if kib <= 0 else round(kib / 1024, 1)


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


def igpu_memory_snapshot() -> GpuMemorySnapshot | None:
    """The smaller secondary amdgpu card's total usage, when a second card exists."""
    cards = _sysfs_cards()
    if len(cards) < 2:
        return None
    primary = max(cards, key=lambda card: card[2])
    others = [card for card in cards if card[0] != primary[0]]
    adapter_id, used_mb, total_mb = min(others, key=lambda card: card[2])
    return GpuMemorySnapshot(used_mb=used_mb, total_mb=total_mb, process_used_mb=None, adapter_id=adapter_id)


def rocm_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    """Read system ROCm VRAM usage and optional per-process usage, or the amdgpu sysfs counters."""
    memory = _get_rocm_memory()
    process_mb = _get_process_vram(pid) if pid is not None else None
    if memory is None:
        base = sysfs_snapshot()
        if base is None:
            return None
        return GpuMemorySnapshot(base.used_mb, base.total_mb, process_mb, adapter_id=base.adapter_id)
    used_mb, total_mb = memory
    return GpuMemorySnapshot(used_mb, total_mb, process_mb)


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
    """Best-effort per-process VRAM rows from amd-smi, falling back to DRM fdinfo."""
    data = _amd_smi_json(["process", "--json"])
    if data is not None:
        rows: dict[int, GpuProcessUsage] = {}
        for row in _process_vram_rows(data):
            pid = row["pid"]
            existing = rows.get(pid)
            if existing is None:
                rows[pid] = row
            else:
                existing["used_mb"] = round(existing["used_mb"] + row["used_mb"], 1)
        if rows:
            return sorted(rows.values(), key=lambda item: item["used_mb"], reverse=True)
    return _fdinfo_process_vram()


class LinuxAdapterCounter:
    """Stateless Linux counter: each read samples sysfs and the target fdinfo."""

    def __enter__(self) -> "LinuxAdapterCounter":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def samples(self) -> None:
        return None


def _fast_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    memory = _sysfs_memory()
    if memory is None:
        return None
    used_mb, total_mb, adapter_id = memory
    process_mb = None
    if pid is not None:
        kib = _fdinfo_pid_kib(Path("/proc") / str(pid) / "fdinfo", _card_pdev(adapter_id))
        if kib > 0:
            process_mb = round(kib / 1024, 1)
    return GpuMemorySnapshot(used_mb, total_mb, process_mb, adapter_id=adapter_id)


def adapter_counter() -> GpuAdapterCounter:
    """Create the Linux sysfs/fdinfo counter."""
    return LinuxAdapterCounter()


def parse_adapter_counter(counter: GpuAdapterCounter) -> GpuMemorySnapshot | None:
    """Read the current adapter-only sysfs snapshot."""
    _ = counter
    return _fast_snapshot()


def parse_process_counter(counter: GpuAdapterCounter, pid: int) -> GpuMemorySnapshot | None:
    """Read the current adapter and target-process fdinfo snapshot."""
    _ = counter
    return _fast_snapshot(pid)


def adapter_gpu_memory_snapshot() -> GpuMemorySnapshot | None:
    """Adapter-only sysfs snapshot for settle checks and post-request rows."""
    return _fast_snapshot()


ADAPTER_COUNTER_SOURCE = "Linux sysfs adapter counter"
PROCESS_COUNTER_SOURCE = "Linux fdinfo process counter"
