"""Runtime helpers for the hosted workbench VRAM probe."""

import json
import os
import secrets
import threading
import time
from typing import Any, TypedDict

import requests

from scripts.launchers.runtime import gpu_memory
from scripts.launchers.runtime.resources import start_process_resources, stop_resource_watcher, summarize_resources
from scripts.tests.shared.paths import RunPaths

TOKEN = secrets.token_urlsafe(24)
HEADERS = {"X-Workbench-Token": TOKEN}


class _MemorySnapshot(TypedDict):
    used_mb: float | None
    process_used_mb: float | None
    other_ai_mb: float | None
    other_non_ai_mb: float | None
    total_mb: float | None
    available_mb: float | None


def memory_snapshot(snapshot: Any) -> _MemorySnapshot | None:
    """One GPU snapshot as a JSON-safe comparison row."""
    if snapshot is None:
        return None
    return {
        "used_mb": snapshot.used_mb,
        "process_used_mb": snapshot.process_used_mb,
        "other_ai_mb": snapshot.other_ai_mb,
        "other_non_ai_mb": snapshot.other_non_ai_mb,
        "total_mb": snapshot.total_mb,
        "available_mb": snapshot.available_mb,
    }


def _api(
    session: requests.Session,
    method: str,
    base: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 180,
) -> dict[str, Any]:
    url = base + path
    if method == "GET":
        response = session.get(url, headers=HEADERS, timeout=timeout)
    else:
        response = session.post(
            url, json=payload, headers={**HEADERS, "Content-Type": "application/json"}, timeout=timeout
        )
    if not response.ok:
        raise RuntimeError(f"{method} {path} answered {response.status_code}: {response.text[:300]}")
    return response.json()


def _await_workbench(session: requests.Session, base: str, deadline: float) -> dict[str, Any]:
    last = ""
    while time.monotonic() < deadline:
        try:
            response = session.get(base + "/api/speech-lifecycle", headers=HEADERS, timeout=3)
            if response.ok:
                payload = response.json()
                if isinstance(payload, dict) and "stages" in payload:
                    return payload
                last = str(payload)[:160]
            else:
                last = f"HTTP {response.status_code}"
        except Exception as error:
            last = str(error)
        time.sleep(0.2)
    raise TimeoutError(f"workbench practice runtime did not become ready: {last}")


def _set_stage(adapter: gpu_memory.GpuMemoryMonitor, monitors: list[gpu_memory.GpuMemoryMonitor], stage: str) -> None:
    adapter.stage = stage
    for monitor in monitors:
        monitor.stage = stage


def _process_snapshots(pids: dict[str, int | None]) -> dict[str, _MemorySnapshot | None]:
    return {
        stage: memory_snapshot(gpu_memory.get_gpu_memory_snapshot(pid)) if pid else None for stage, pid in pids.items()
    }


def _wait_stable(deadline_seconds: float = 90.0, minimum_seconds: float = 3.0) -> dict[str, Any]:
    started = time.monotonic()
    stable = 0
    last: float | None = None
    samples = 0
    while time.monotonic() - started < deadline_seconds:
        time.sleep(1.0)
        samples += 1
        snapshot = gpu_memory.get_adapter_snapshot()
        value = None if snapshot is None else snapshot.used_mb
        if value is not None and last is not None and abs(value - last) < 50:
            stable += 1
        else:
            stable = 0
        last = value
        if stable >= 4 and time.monotonic() - started >= minimum_seconds:
            return {"seconds": round(time.monotonic() - started, 2), "samples": samples, "stable": True}
    return {"seconds": round(time.monotonic() - started, 2), "samples": samples, "stable": False}


def _wait_image_loaded(pid: int, deadline_seconds: float = 120.0) -> dict[str, Any]:
    started = time.monotonic()
    while time.monotonic() - started < deadline_seconds:
        snapshot = gpu_memory.get_gpu_memory_snapshot(pid)
        used = None if snapshot is None else snapshot.process_used_mb
        if used is not None and used > 100:
            return {"seconds": round(time.monotonic() - started, 2), **_wait_stable(60.0, 3.0)}
        time.sleep(1.0)
    return {"seconds": round(time.monotonic() - started, 2), "stable": False}


def _start_monitor(pid: int, run: RunPaths, name: str, stage: str) -> gpu_memory.GpuMemoryMonitor:
    monitor = gpu_memory.GpuMemoryMonitor(pid, run.logs / f"{name}-process-vram.jsonl", fast_process=True)
    monitor.stage = stage
    monitor.__enter__()
    return monitor


def _start_run_resources(phase) -> tuple[threading.Event, list[dict[str, Any]], Any]:
    """Start full RAM, CPU and SSD sampling for one workbench stage run."""
    return start_process_resources(None, os.getpid(), phase)


def _finish_run_resources(
    run: RunPaths, name: str, stop: threading.Event, samples: list[dict[str, Any]], thread: Any
) -> dict[str, Any]:
    """Stop sampling, keep raw samples in logs and return the summarized resource report."""
    stop_resource_watcher(stop, thread)
    (run.logs / f"{name}-resources.json").write_text(json.dumps(samples, indent=2) + "\n", encoding="utf-8")
    return summarize_resources(samples)


def _start_adapter_and_resources(
    run: RunPaths, label: str
) -> tuple[gpu_memory.GpuMemoryMonitor, threading.Event, list[dict[str, Any]], Any]:
    """Start adapter VRAM and host resource sampling for one workbench measurement."""
    adapter = gpu_memory.GpuMemoryMonitor(None, run.logs / f"{label}-adapter-vram.jsonl", fast_adapter=True)
    adapter.stage = "baseline"
    adapter.__enter__()
    stop, samples, thread = _start_run_resources(lambda: adapter.stage)
    return adapter, stop, samples, thread
