"""Workbench dashboard status read model: GPU, RAM, models and services."""

import os
import platform
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TypedDict

from src.config import launcher_base as base_cfg
from src.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot
from src.launchers.runtime.memory_consumers import RamRow, ram_snapshot
from src.launchers.workbench import data_mount
from src.launchers.workbench.cache import cached
from src.launchers.workbench.data_mount import DataMountRow
from src.launchers.workbench.views.models_view import ModelRow, model_rows
from src.launchers.workbench.views.service_view import ServiceRow, service_rows


class GpuRow(TypedDict):
    used_mb: float
    total_mb: float | None
    available_mb: float | None
    process_used_mb: float | None
    adapter_id: str | None


def _platform_name() -> str:
    """The host description without platform.platform() spawning uname -p."""
    info = platform.uname()
    return " ".join(part for part in (info.system, info.release, info.machine) if part)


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
    data_mount: Callable[[], DataMountRow] | None = None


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
    data_mount_provider = data_mount.status_row if active.data_mount is None else active.data_mount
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
            "platform": _platform_name(),
            "pid": os.getpid(),
        },
        "gpu": gpu,
        "ram": ram,
        "data_mount": data_mount_provider(),
        "services": services,
        "models": {"total": len(models), "installed": sum(1 for row in models if row["installed"])},
    }
