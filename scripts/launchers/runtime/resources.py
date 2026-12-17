"""Sample task-owned process resources and system activity on the benchmark clock.

Sampling only records. Runs are never aborted for RAM or VRAM levels, because applications greedily
expand into free RAM yet still work under pressure. Memory caps belong inside the frameworks
themselves (offload, tiling, DynamicVRAM), not in an external watcher. The whole-run deadline is the
one abort that remains.
"""

import statistics
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import psutil

from scripts.launchers import launch_util
from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor
from scripts.launchers.shared.services.process import owned_module_worker


@dataclass(frozen=True)
class _SamplerSources:
    cpu_count: Callable[[], int | None]
    process: Callable[[int], Any]
    cpu_percent: Callable[[], float]
    virtual_memory: Callable[[], Any]
    disk_io_counters: Callable[[], Any]
    no_such_process: type[BaseException]
    error: type[BaseException]


def _default_sampler() -> _SamplerSources:
    return _SamplerSources(
        cpu_count=psutil.cpu_count,
        process=psutil.Process,
        cpu_percent=psutil.cpu_percent,
        virtual_memory=psutil.virtual_memory,
        disk_io_counters=psutil.disk_io_counters,
        no_such_process=psutil.NoSuchProcess,
        error=psutil.Error,
    )


@contextmanager
def monitor_process(
    process,
    gpu_log,
    seconds: float = 240,
    phase: Callable[[], str] = lambda: "resident",
    worker_module: str | None = None,
    *,
    monitor_factory: Callable[..., Any] | None = None,
    watcher: Callable[..., Any] | None = None,
):
    """Reuse CPU/RSS and GPU samplers for one owned process. Absent counters stay unknown.

    a guard kill is the run's outcome, so the summary names
    it rather than leaving it in one sample
    """

    launcher_pid = process.pid
    if worker_module:
        process = owned_module_worker(process, worker_module)

    stop, samples, result = threading.Event(), [], {}
    watch = watch_resources if watcher is None else watcher
    factory = GpuMemoryMonitor if monitor_factory is None else monitor_factory
    worker = threading.Thread(
        target=watch, args=(process, stop, samples, time.monotonic() + seconds, phase), daemon=True
    )
    gpu = factory(process.pid, gpu_log)
    try:
        with gpu:
            worker.start()
            try:
                yield result
            finally:
                stop.set()
                worker.join(timeout=5)
    finally:
        result.update(
            pid=process.pid,
            launcher_pid=launcher_pid,
            cpu_ram=summarize_resources(samples),
            gpu=gpu.summary(),
            guard_abort=next((sample["abort"] for sample in samples if "abort" in sample), None),
        )


def start_resource_watcher(
    process, pid: int, stop, traces, deadline, phase: Callable[[], str], started: float
) -> threading.Thread:
    """Start the shared resource sampler for one benchmark backend process."""
    watcher = threading.Thread(
        target=watch_resources,
        args=(SimpleNamespace(pid=pid, poll=process.poll), stop, traces, deadline, phase, started),
        daemon=True,
    )
    watcher.start()
    return watcher


def stop_watched_process(process, stop, watcher) -> None:
    """Stop the watcher and clean up the owned backend process."""
    stop.set()
    if watcher:
        watcher.join(timeout=5)
    if process.poll() is None:
        launch_util.kill_process_tree(process.pid)
    process.wait(timeout=15)


def watch_resources(
    process,
    stop,
    samples,
    deadline,
    phase: Callable[[], str] = lambda: "unknown",
    clock_origin: float | None = None,
    *,
    sampler: _SamplerSources | None = None,
    kill: Callable[[int], Any] | None = None,
):
    source = _default_sampler() if sampler is None else sampler
    terminate = launch_util.kill_process_tree if kill is None else kill
    logical = source.cpu_count() or 1
    try:
        target = source.process(process.pid)
        target.cpu_percent()
    except source.no_such_process:
        return
    source.cpu_percent()
    started = time.monotonic() if clock_origin is None else clock_origin
    previous = None
    while not stop.is_set() and process.poll() is None:
        now = time.monotonic()
        memory = source.virtual_memory()
        disk = source.disk_io_counters()
        sample: dict[str, Any] = {
            "time": time.time(),
            "seconds": now - started,
            "phase": phase(),
            "logical_cpus": logical,
            "available_gib": memory.available / 2**30,
            "system_ram_used_percent": memory.percent,
            "system_cpu_percent": source.cpu_percent() if previous else None,
            "process_rss_bytes": None,
            "process_cpu_percent_machine": None,
            "process_cpu_percent_one_core": None,
            "process_cpu_seconds": None,
            "process_io_read_bytes": None,
            "process_io_write_bytes": None,
            "system_disk_read_bytes": disk.read_bytes if disk else None,
            "system_disk_write_bytes": disk.write_bytes if disk else None,
        }
        try:
            with target.oneshot():
                sample["process_rss_bytes"] = target.memory_info().rss
                cpu = target.cpu_percent() if previous else None
                times = target.cpu_times()
                io = target.io_counters()
                sample.update(
                    process_cpu_percent_one_core=cpu,
                    process_cpu_percent_machine=cpu / logical if cpu is not None else None,
                    process_cpu_seconds=times.user + times.system,
                    process_io_read_bytes=io.read_bytes,
                    process_io_write_bytes=io.write_bytes,
                )
        except (source.error, AttributeError):
            pass
        for name in ("system_disk_read_bytes", "system_disk_write_bytes"):
            current, before = sample[name], previous.get(name) if previous else None
            sample[name + "_per_second"] = (
                (current - before) / (now - previous["_monotonic"])
                if previous is not None and current is not None and before is not None and current >= before
                else None
            )
        sample["_monotonic"] = now
        samples.append(sample)
        previous = sample
        if now > deadline:
            sample["abort"] = "whole-run budget exhausted"
            terminate(process.pid)
            return
        stop.wait(0.5)


def summarize_resources(samples: list[dict[str, Any]]) -> dict[str, Any]:
    def summary(rows):
        data = {}
        for name in (
            "system_cpu_percent",
            "process_cpu_percent_machine",
            "process_rss_bytes",
            "system_disk_read_bytes_per_second",
            "system_disk_write_bytes_per_second",
        ):
            values = [row[name] for row in rows if row.get(name) is not None]
            data[name] = {
                "median": statistics.median(values) if values else None,
                "maximum": max(values) if values else None,
            }
        for name in (
            "process_cpu_seconds",
            "process_io_read_bytes",
            "process_io_write_bytes",
            "system_disk_read_bytes",
            "system_disk_write_bytes",
        ):
            values = [row[name] for row in rows if row.get(name) is not None]
            data[name + "_delta"] = values[-1] - values[0] if len(values) > 1 and values[-1] >= values[0] else None
        return data

    return {
        "guards": {"whole_run_deadline_enforced": any("abort" in row for row in samples)},
        "whole_run": summary(samples),
        "phases": {
            phase: summary([row for row in samples if row["phase"] == phase])
            for phase in dict.fromkeys(row["phase"] for row in samples)
        },
        "limits": [
            "CPU process percent normalized to total logical CPUs; one-core scale also retained in trace.",
            "Process data is server PID only. System CPU/disk includes other applications.",
            "Process I/O counters are not physical SSD bytes; cached/mapped/network I/O can differ.",
            "System disk counters aggregate disks; no SSD-specific busy time, queue depth or wear measured.",
            "OS/shader/file caches not reset; null means unavailable. Samples about 0.5 seconds apart.",
        ],
    }
