"""Windows GPU memory snapshots from performance counters and DXGI adapter totals."""

import ctypes
import json
import re
import subprocess
import threading
import uuid
from _ctypes import CFuncPtr
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import NamedTuple

import psutil

from src.config import project_config as project_cfg
from src.launchers.runtime import gpu_memory as common
from src.launchers.runtime.linux import gpu_memory as rocm_memory
from src.launchers.runtime.windows.gpu_counter import WindowsAdapterCounter
from src.shared.platform.gpu_memory_types import GpuAdapterCounter, GpuMemorySnapshot, GpuProcessUsage

__all__ = [
    "PROCESS_COUNTER_SOURCE",
    "WindowsProcess",
    "adapter_counter",
    "adapter_gpu_memory_snapshot",
    "gpu_memory_snapshot",
    "gpu_process_usage",
    "igpu_memory_snapshot",
    "parse_adapter_counter",
    "parse_process_counter",
    "parse_windows_memory",
]


class WindowsProcess(NamedTuple):
    """The name and command line one Windows process reports for itself."""

    name: str
    command_line: str


def _get_windows_processes(pid: int) -> tuple[set[int], dict[int, WindowsProcess]]:
    """The target's process tree with each process's name and command line, from psutil."""
    details: dict[int, WindowsProcess] = {}
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except (psutil.Error, OSError):
        return {pid}, {}
    for process in processes:
        try:
            details[process.pid] = WindowsProcess(process.name(), " ".join(process.cmdline()))
        except (psutil.Error, OSError):
            continue
    return set(details) | {pid}, details


_AI_PROCESS_NAMES = {
    project_cfg.exe_name(name)
    for name in ("koboldcpp", "koboldcpp-nocuda", "koboldcpp-launcher", "audiocpp_server", "llama-server", "sd-server")
}


def _is_ai_process(details: WindowsProcess) -> bool:
    name, command_line = details
    name = name.lower()
    command_line = command_line.lower()
    python_names = {project_cfg.exe_name("python"), project_cfg.exe_name("pythonw")}
    return name in _AI_PROCESS_NAMES or (name in python_names and "src" in command_line)


def _adapter_key(path: str) -> str | None:
    match = re.search(r"(luid_[^\\]+)", path)
    return match.group(1) if match else None


def _get_windows_memory(pid: int | None) -> GpuMemorySnapshot | None:
    target_pids, process_names = _get_windows_processes(pid) if pid is not None else (set(), {})
    script = (
        "$c = Get-Counter -Counter "
        "'\\GPU Adapter Memory(*)\\Dedicated Usage',"
        "'\\GPU Adapter Memory(*)\\Shared Usage',"
        "'\\GPU Process Memory(*)\\Local Usage'; "
        "$c.CounterSamples | ForEach-Object { [PSCustomObject]@{Path=$_.Path;Value=$_.CookedValue} } | "
        "ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=common.GPU_SETTINGS.query_timeout_s,
            check=False,
        )
        samples = json.loads(result.stdout)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    return parse_windows_memory(samples, target_pids, process_names)


class SampleBatch(NamedTuple):
    """Adapter totals in MB and per-process usage rows from one Get-Counter sample."""

    adapter_mb: dict[str, float]
    adapter_shared_mb: dict[str, float]
    process_samples: list[tuple[str, int, float]]


def _collect_samples(samples: object) -> SampleBatch:
    """Split Get-Counter JSON into adapter totals (MB) and per-process usage (MB)."""
    entries = [samples] if isinstance(samples, dict) else samples
    adapter_mb: dict[str, float] = {}
    adapter_shared_mb: dict[str, float] = {}
    process_samples: list[tuple[str, int, float]] = []
    if not isinstance(entries, list):
        return SampleBatch(adapter_mb, adapter_shared_mb, process_samples)
    for sample in entries:
        if not isinstance(sample, dict):
            continue
        path = str(sample.get("Path", "")).lower()
        value = sample.get("Value")
        if not isinstance(value, (int, float)):
            continue
        adapter = _adapter_key(path)
        if adapter is None:
            continue
        value_mb = float(value) / (1024 * 1024)
        if "gpu adapter memory" in path:
            if "shared usage" in path:
                adapter_shared_mb[adapter] = adapter_shared_mb.get(adapter, 0.0) + value_mb
            else:
                adapter_mb[adapter] = adapter_mb.get(adapter, 0.0) + value_mb
        elif "gpu process memory" in path and path.endswith("local usage"):
            match = re.search(r"pid_(\d+)", path)
            if match:
                process_samples.append((adapter, int(match.group(1)), value_mb))
    return SampleBatch(adapter_mb, adapter_shared_mb, process_samples)


def _attribute_usage(
    adapter_mb: dict[str, float], process_samples: list[tuple[str, int, float]], target_pids: set[int]
) -> dict[str, float]:
    return {
        adapter: sum(
            value for key, process_id, value in process_samples if key == adapter and process_id in target_pids
        )
        for adapter in adapter_mb
    }


def _selected_adapter(adapter_mb: dict[str, float], target_usage: dict[str, float]) -> str:
    """Prefer the adapter our own pids touch. Fall back to the busiest one."""
    selection = target_usage if max(target_usage.values(), default=0.0) else adapter_mb
    return max(selection, key=lambda adapter: selection[adapter])


def _split_process_memory(
    process_samples: list[tuple[str, int, float]],
    selected_adapter: str,
    target_pids: set[int],
    process_names: Mapping[int, WindowsProcess],
) -> tuple[float | None, float | None, float | None]:
    process_mb: float | None = None
    other_ai_mb: float | None = None
    other_non_ai_mb: float | None = None
    for adapter, process_id, value_mb in process_samples:
        if adapter != selected_adapter:
            continue
        if process_id in target_pids:
            process_mb = (process_mb or 0.0) + value_mb
        elif _is_ai_process(process_names.get(process_id, WindowsProcess("", ""))):
            other_ai_mb = (other_ai_mb or 0.0) + value_mb
        else:
            other_non_ai_mb = (other_non_ai_mb or 0.0) + value_mb
    return process_mb, other_ai_mb, other_non_ai_mb


def parse_windows_memory(
    samples: object, target_pids: set[int], process_names: Mapping[int, WindowsProcess]
) -> GpuMemorySnapshot | None:
    """Use the adapter-wide total. per-process rows use Local Usage, not inflated Dedicated Usage."""
    adapter_mb, adapter_shared_mb, process_samples = _collect_samples(samples)
    if not adapter_mb:
        return None
    selected = _selected_adapter(adapter_mb, _attribute_usage(adapter_mb, process_samples, target_pids))
    process_mb, other_ai_mb, other_non_ai_mb = _split_process_memory(
        process_samples, selected, target_pids, process_names
    )
    return GpuMemorySnapshot(
        adapter_mb[selected],
        None,
        process_mb,
        other_ai_mb,
        other_non_ai_mb,
        selected,
        shared_used_mb=adapter_shared_mb.get(selected),
    )


class _AdapterDesc(ctypes.Structure):
    _fields_ = [
        ("description", ctypes.c_wchar * 128),
        ("vendor_id", ctypes.c_uint),
        ("device_id", ctypes.c_uint),
        ("subsys_id", ctypes.c_uint),
        ("revision", ctypes.c_uint),
        ("dedicated_video", ctypes.c_size_t),
        ("dedicated_system", ctypes.c_size_t),
        ("shared_system", ctypes.c_size_t),
        ("flags", ctypes.c_uint),
    ]


_DXGI_TOTAL_MB: dict[str, float | None] = {}


def _com_method(obj: ctypes.c_void_p, index: int, prototype: type[CFuncPtr]) -> Callable[..., int]:
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p)).contents
    table = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))
    return prototype(table[index])


def _dxgi_total_mb() -> float | None:
    """Dedicated total of the largest DXGI adapter. The performance counters report usage only."""
    if "value" in _DXGI_TOTAL_MB:
        return _DXGI_TOTAL_MB["value"]
    total: float | None = None
    try:
        dxgi = ctypes.WinDLL("dxgi.dll")
        factory = ctypes.c_void_p()
        iid = ctypes.create_string_buffer(uuid.UUID("7b7166ec-21c7-44ae-b21a-c9ae321ae369").bytes_le)
        if dxgi.CreateDXGIFactory(ctypes.byref(iid), ctypes.byref(factory)) == 0 and factory:
            enum_adapters = _com_method(
                factory,
                7,
                ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)),
            )
            index = 0
            while True:
                adapter = ctypes.c_void_p()
                if enum_adapters(factory, index, ctypes.byref(adapter)) != 0 or not adapter:
                    break
                desc = _AdapterDesc()
                get_desc = _com_method(
                    adapter, 8, ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_AdapterDesc))
                )
                if get_desc(adapter, ctypes.byref(desc)) == 0 and desc.dedicated_video:
                    mb = desc.dedicated_video / 2**20
                    total = mb if total is None else max(total, mb)
                _com_method(adapter, 2, ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p))(adapter)
                index += 1
            _com_method(factory, 2, ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p))(factory)
    except (AttributeError, OSError, ValueError):
        total = None
    _DXGI_TOTAL_MB["value"] = total
    return total


def igpu_memory_snapshot() -> GpuMemorySnapshot | None:
    """Integrated GPU totals are not isolated from the selected adapter on Windows."""
    return None


def gpu_memory_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    """Windows performance-counter snapshot, falling back to ROCm tools when present."""
    if snapshot := _get_windows_memory(pid):
        if snapshot.total_mb is None and (total := _dxgi_total_mb()) is not None:
            snapshot = replace(snapshot, total_mb=total)
        return snapshot
    return rocm_memory.rocm_snapshot(pid)


class _CounterHolder:
    def __init__(self) -> None:
        self.value: GpuAdapterCounter | None = None


_persistent_counter = _CounterHolder()
_persistent_counter_lock = threading.Lock()


def adapter_counter() -> GpuAdapterCounter:
    """Create the Windows persistent PDH adapter counter."""
    return WindowsAdapterCounter()


def parse_adapter_counter(counter: GpuAdapterCounter) -> GpuMemorySnapshot | None:
    """Read one persistent-counter sample into the shared snapshot shape."""
    return parse_windows_memory(counter.samples(), set(), {})


def parse_process_counter(counter: GpuAdapterCounter, pid: int) -> GpuMemorySnapshot | None:
    """Read one persistent-counter sample for the adapter and the target process tree."""
    target_pids, process_names = _get_windows_processes(pid)
    snapshot = parse_windows_memory(counter.samples(), target_pids, process_names)
    if snapshot is not None and snapshot.total_mb is None and (total := _dxgi_total_mb()) is not None:
        snapshot = replace(snapshot, total_mb=total)
    return snapshot


def gpu_process_usage() -> list[GpuProcessUsage]:
    """Per-process dedicated GPU memory in MB for the busiest adapter."""
    try:
        with adapter_counter() as counter:
            samples = counter.samples()
    except Exception:
        return []
    adapter_mb, _shared, process_samples = _collect_samples(samples)
    if not process_samples:
        return []
    totals: dict[str, float] = {}
    for adapter, _pid, value_mb in process_samples:
        totals[adapter] = totals.get(adapter, 0.0) + value_mb
    selected = _selected_adapter(adapter_mb, {}) if adapter_mb else max(totals, key=totals.__getitem__)
    by_pid: dict[int, float] = {}
    for adapter, process_id, value_mb in process_samples:
        if adapter == selected:
            by_pid[process_id] = by_pid.get(process_id, 0.0) + value_mb
    return [
        {"pid": process_id, "used_mb": round(value_mb, 1), "adapter_id": selected}
        for process_id, value_mb in sorted(by_pid.items(), key=lambda item: item[1], reverse=True)
        if value_mb > 0
    ]


def adapter_gpu_memory_snapshot(
    *,
    holder: _CounterHolder | None = None,
    counter_factory: Callable[[], GpuAdapterCounter] | None = None,
    total_mb_fn: Callable[[], float | None] | None = None,
) -> GpuMemorySnapshot | None:
    """Adapter-only snapshot from one persistent counter, created on first use."""
    cache = _persistent_counter if holder is None else holder
    with _persistent_counter_lock:
        try:
            counter = cache.value
            if counter is None:
                create = adapter_counter if counter_factory is None else counter_factory
                counter = create()
                cache.value = counter
            snapshot = parse_adapter_counter(counter)
        except Exception:
            cache.value = None
            return None
    if snapshot is not None and snapshot.total_mb is None:
        total = _dxgi_total_mb if total_mb_fn is None else total_mb_fn
        snapshot = replace(snapshot, total_mb=total())
    return snapshot


ADAPTER_COUNTER_SOURCE = "persistent Windows PDH adapter counter"
PROCESS_COUNTER_SOURCE = "persistent Windows PDH process counter"
