"""Current host RAM and GPU memory consumers by process, marking Workbench-owned roles and harnesses."""

from collections.abc import Callable, Iterable, Mapping
from typing import Any, TypedDict

import psutil

from src.config import project_config as project_cfg
from src.launchers.runtime.gpu_memory import get_adapter_snapshot, get_gpu_memory_snapshot, get_igpu_snapshot
from src.shared.platform import api as platform_api
from src.shared.platform.gpu_memory_types import GpuMemorySnapshot, GpuProcessUsage

MODEL_ROLES = (
    ("llama-server", "llama.cpp model"),
    ("sd-server", "sd.cpp image model"),
    ("audiocpp", "AudioCpp model"),
    ("koboldcpp", "KoboldCpp model"),
)
HARNESS_ROLES = (
    ("freehand", "FreeHand harness"),
    ("oppi", "Oppi harness"),
    ("pi", "Pi harness"),
    ("codex", "Codex harness"),
)
WORKBENCH_SCRIPT_HINTS = ("src.launchers.", "src.tools.", "src.download.", "src.tests.", "src.benchmarks.")
MAX_RAM_ROWS = 40
ProcessIterator = Callable[..., Iterable[Any]]


class RamRow(TypedDict):
    """Host RAM totals and usage in bytes."""

    total_bytes: int
    used_bytes: int
    available_bytes: int


class ProcessConsumer(TypedDict):
    """One process row in the memory consumer view."""

    pid: int
    name: str
    scope: str
    role: str
    vram_mb: float | None
    ram_bytes: int
    command: str


def ram_snapshot() -> RamRow | None:
    try:
        memory = psutil.virtual_memory()
    except (psutil.Error, OSError):
        return None
    total = int(memory.total)
    available = int(memory.available)
    return {"total_bytes": total, "used_bytes": max(total - available, 0), "available_bytes": available}


def _vram_summary(snapshot: GpuMemorySnapshot | None) -> dict[str, object]:
    if snapshot is None:
        return {"used_mb": None, "total_mb": None, "available_mb": None, "adapter_id": None}
    return {
        "used_mb": snapshot.used_mb,
        "total_mb": snapshot.total_mb,
        "available_mb": snapshot.available_mb,
        "adapter_id": snapshot.adapter_id,
    }


def _harness_role(name: str, command_line: str) -> str:
    lowered_name = name.casefold()
    if "freehand" in lowered_name:
        return "FreeHand harness"
    if lowered_name.startswith("codex"):
        return "Codex harness"
    normalized = command_line.replace("\\", "/").casefold()
    for harness_id, label in HARNESS_ROLES:
        component = project_cfg.component(f"coding_agent/{harness_id}")
        markers = (component.framework_dir.as_posix().casefold(), component.state_dir.as_posix().casefold())
        if any(marker in normalized for marker in markers):
            return label
    web_runtime = project_cfg.PI_WEB_RUNTIME_DIR.as_posix().casefold()
    if web_runtime in normalized:
        return "Harness web"
    return ""


def _inferred_role(name: str, command_line: str) -> str:
    lowered = f"{name} {command_line}".casefold()
    for token, role in MODEL_ROLES:
        if token in lowered:
            return role
    if "comfyui" in lowered or ("main.py" in lowered and "python" in lowered and "framework" in lowered):
        return "ComfyUI model"
    harness = _harness_role(name, command_line)
    if harness:
        return harness
    if any(hint in command_line.casefold() for hint in WORKBENCH_SCRIPT_HINTS):
        return "Workbench script"
    return ""


def _role_for(pid: int, name: str, command_line: str, roles: Mapping[int, str], workbench_pid: int | None) -> str:
    if pid == workbench_pid:
        return "Workbench server"
    explicit = roles.get(pid)
    if explicit:
        return explicit
    return _inferred_role(name, command_line)


def _process_row(
    info: Mapping[str, Any], roles: Mapping[int, str], workbench_pid: int | None, vram_by_pid: Mapping[int, float]
) -> ProcessConsumer | None:
    try:
        pid = int(info.get("pid") or 0)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    memory = info.get("memory_info")
    ram_bytes = int(getattr(memory, "rss", 0) or 0)
    vram_mb = vram_by_pid.get(pid)
    if ram_bytes <= 0 and not vram_mb:
        return None
    name = str(info.get("name") or f"pid {pid}")
    command_line = " ".join(str(part) for part in (info.get("cmdline") or []))
    role = _role_for(pid, name, command_line, roles, workbench_pid)
    return {
        "pid": pid,
        "name": name,
        "scope": "Workbench" if role else "Other",
        "role": role or "External",
        "vram_mb": vram_mb,
        "ram_bytes": ram_bytes,
        "command": command_line[:240],
    }


def _vram_by_pid(rows: Iterable[GpuProcessUsage]) -> dict[int, float]:
    totals: dict[int, float] = {}
    for row in rows:
        pid, used = row["pid"], row["used_mb"]
        if pid > 0 and used > 0:
            totals[pid] = totals.get(pid, 0.0) + used
    return totals


def _select_consumers(rows: list[ProcessConsumer]) -> list[ProcessConsumer]:
    ordered = sorted(rows, key=lambda row: row["ram_bytes"], reverse=True)
    selected = {row["pid"]: row for row in ordered[:MAX_RAM_ROWS]}
    for row in rows:
        if row["scope"] == "Workbench" or row["vram_mb"]:
            selected.setdefault(row["pid"], row)
    return sorted(selected.values(), key=lambda row: (row["vram_mb"] or 0, row["ram_bytes"]), reverse=True)


def _read_gpu_processes(vram_rows: Callable[[], Iterable[GpuProcessUsage]] | None) -> dict[int, float]:
    try:
        rows = platform_api.gpu_process_usage() if vram_rows is None else list(vram_rows())
    except Exception:
        return {}
    return _vram_by_pid(rows)


def _read_adapter_snapshot(adapter_snapshot: Callable[[], GpuMemorySnapshot | None] | None) -> GpuMemorySnapshot | None:
    try:
        return (get_adapter_snapshot() or get_gpu_memory_snapshot()) if adapter_snapshot is None else adapter_snapshot()
    except Exception:
        return None


def _read_igpu_snapshot(igpu_snapshot: Callable[[], GpuMemorySnapshot | None] | None) -> GpuMemorySnapshot | None:
    try:
        return get_igpu_snapshot() if igpu_snapshot is None else igpu_snapshot()
    except Exception:
        return None


def _add_unattributed_vram(rows: list[ProcessConsumer], snapshot: GpuMemorySnapshot | None) -> list[ProcessConsumer]:
    if snapshot is None or snapshot.used_mb is None:
        return rows
    attributed = sum(float(row["vram_mb"] or 0.0) for row in rows)
    residual = round(snapshot.used_mb - attributed, 1)
    if residual <= 0:
        return rows
    rows.append(
        {
            "pid": 0,
            "name": "Unattributed VRAM",
            "scope": "Other",
            "role": "External",
            "vram_mb": residual,
            "ram_bytes": 0,
            "command": "",
        }
    )
    return rows


def usage(
    *,
    roles: Mapping[int, str] | None = None,
    workbench_pid: int | None = None,
    process_iter: ProcessIterator = psutil.process_iter,
    vram_rows: Callable[[], Iterable[GpuProcessUsage]] | None = None,
    adapter_snapshot: Callable[[], GpuMemorySnapshot | None] | None = None,
    igpu_snapshot: Callable[[], GpuMemorySnapshot | None] | None = None,
    ram_provider: Callable[[], RamRow | None] | None = None,
) -> dict[str, object]:
    """Current RAM and VRAM totals plus the main consuming processes."""
    vram_by_pid = _read_gpu_processes(vram_rows)
    active_roles = {} if roles is None else roles
    rows: list[ProcessConsumer] = []
    for process in process_iter(["pid", "name", "memory_info", "cmdline"]):
        info = getattr(process, "info", {})
        row = _process_row(info, active_roles, workbench_pid, vram_by_pid)
        if row is not None:
            rows.append(row)
    snapshot = _read_adapter_snapshot(adapter_snapshot)
    igpu_snapshot_row = _read_igpu_snapshot(igpu_snapshot)
    rows = _add_unattributed_vram(rows, snapshot)
    return {
        "ram": ram_snapshot() if ram_provider is None else ram_provider(),
        "vram": _vram_summary(snapshot),
        "igpu": _vram_summary(igpu_snapshot_row),
        "processes": _select_consumers(rows),
    }
