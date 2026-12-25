"""Automatic resource evidence for live benchmark backend sessions."""

import json
import os
import threading
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any, TypedDict

from scripts.benchmarks.shared.paths import RunPaths
from scripts.config import project_config as project_cfg
from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor, MonitorSummary, get_gpu_memory_snapshot
from scripts.launchers.runtime.resources import start_resource_watcher, summarize_resources

MEMORY_SOURCE = "Windows dedicated-memory counters; per-process allocations and whole-adapter usage are distinct"
VRAM_CAVEATS = [
    line[2:].strip()
    for line in (project_cfg.REPORT_TEMPLATES_DIR / "VRAM-CAVEATS.md").read_text(encoding="utf-8").splitlines()
    if line.startswith("- ")
]


class BackendEvidence(TypedDict):
    """One watched backend: whether its pids were identified, and what each one used."""

    status: str
    processes: list[dict[str, Any]]


class ResourceEvidence(TypedDict):
    """The unified `resources.json` document: VRAM, host CPU/RAM/SSD evidence and limits."""

    execution_context: dict[str, Any] | None
    vram: dict[str, Any]
    host: dict[str, Any]
    limits: list[str]


class ProcessEvidence(MonitorSummary):
    """A monitor summary with the two snapshots it is judged against."""

    baseline: dict[str, Any] | None
    resident: dict[str, Any] | None
    trace: str


def snapshot_dict(pid: int | None = None) -> dict[str, Any] | None:
    """Serialized GPU counters, or None when the counters are unavailable."""
    snapshot = get_gpu_memory_snapshot(pid)
    return None if snapshot is None else asdict(snapshot)


def resource_evidence(
    *,
    vram: dict[str, Any] | None = None,
    host: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    limits: list[str] | None = None,
) -> ResourceEvidence:
    """Build one resources document that carries VRAM and host CPU/RAM/SSD evidence."""
    return {
        "execution_context": context,
        "vram": {} if vram is None else vram,
        "host": {} if host is None else host,
        "limits": list(limits or []),
    }


def write_resource_evidence(run: RunPaths, evidence: ResourceEvidence, *, filename: str = "resources.json") -> None:
    """Write one unified resources artifact and refresh a report that points at it."""
    target = run.artifacts / filename
    target.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    report = run.artifacts / "report.json"
    if filename == "resources.json" and report.exists():
        run.write_report(json.loads(report.read_text(encoding="utf-8")))


def _process_evidence(
    monitor: GpuMemoryMonitor,
    baseline: dict[str, Any] | None,
    resident: dict[str, Any] | None,
    trace: Path,
    source: str = MEMORY_SOURCE,
) -> ProcessEvidence:
    """Per-process VRAM evidence: monitor summary plus baseline, resident snapshot and trace."""
    return {**monitor.summary(), "baseline": baseline, "resident": resident, "trace": str(trace), "source": source}


SnapshotProvider = Callable[..., Any]
MonitorFactory = Callable[..., Any]


class BenchmarkResources:
    def __init__(
        self,
        run: RunPaths,
        context: dict[str, Any],
        fast_adapter_sampling: bool = False,
        *,
        snapshot_provider: SnapshotProvider | None = None,
        monitor_factory: MonitorFactory | None = None,
        resource_watcher: Callable[..., Any] | None = None,
    ) -> None:
        self.run = run
        self.context = context
        self._snapshot = get_gpu_memory_snapshot if snapshot_provider is None else snapshot_provider
        self._monitor = GpuMemoryMonitor if monitor_factory is None else monitor_factory
        self._start_watcher = start_resource_watcher if resource_watcher is None else resource_watcher
        self.adapter = self._monitor(None, run.logs / "vram-adapter.jsonl", fast_adapter=fast_adapter_sampling)
        self.adapter.stage = "startup"
        self.processes: dict[str, list[tuple[int, GpuMemoryMonitor, object]]] = {}
        self.baseline: dict[str, Any] | None = None
        self._resource_started = time.monotonic()
        self._runner_resource_stop = threading.Event()
        self._runner_resource_samples: list[dict[str, Any]] = []
        self._runner_resource_thread: threading.Thread | None = None
        self._resource_stops: dict[str, threading.Event] = {}
        self._resource_samples: dict[str, dict[int, list[dict[str, Any]]]] = {}
        self._resource_threads: dict[str, list[tuple[int, threading.Thread]]] = {}

    def __enter__(self) -> "BenchmarkResources":
        snapshot = self._snapshot()
        self.baseline = None if snapshot is None else asdict(snapshot)
        self.adapter.__enter__()
        self._runner_resource_thread = self._start_watcher(
            None,
            os.getpid(),
            self._runner_resource_stop,
            self._runner_resource_samples,
            float("inf"),
            lambda: self.stage,
            self._resource_started,
        )
        return self

    @property
    def stage(self) -> str:
        return self.adapter.stage

    @stage.setter
    def stage(self, value: str) -> None:
        self.adapter.stage = value
        for processes in self.processes.values():
            for _, monitor, _ in processes:
                monitor.stage = value

    def _halt_resource_watchers(self, name: str) -> None:
        stop = self._resource_stops.pop(name, None)
        if stop is not None:
            stop.set()
        for _pid, thread in self._resource_threads.pop(name, []):
            thread.join(timeout=5)

    def watch_backend(self, name: str, pids: list[int]) -> None:
        """watching the same backend again replaces its monitors, which must not keep sampling."""
        for _pid, monitor, _snapshot in self.processes.pop(name, []):
            monitor.__exit__()
        self._halt_resource_watchers(name)
        self._resource_samples.pop(name, None)
        self.processes[name] = []
        stop = threading.Event()
        self._resource_stops[name] = stop
        self._resource_samples[name] = {}
        self._resource_threads[name] = []
        for pid in pids:
            snapshot = self._snapshot(pid)
            monitor = self._monitor(pid, self.run.logs / f"vram-{name}-{pid}.jsonl")
            monitor.stage = "ready"
            self.processes[name].append((pid, monitor, None if snapshot is None else asdict(snapshot)))
            monitor.__enter__()
            samples: list[dict[str, Any]] = []
            self._resource_samples[name][pid] = samples
            thread = self._start_watcher(
                None, pid, stop, samples, float("inf"), lambda: self.stage, self._resource_started
            )
            self._resource_threads[name].append((pid, thread))

    def _host_summary(self) -> dict[str, Any]:
        return {
            "runner": summarize_resources(self._runner_resource_samples),
            "backends": {
                name: {str(pid): summarize_resources(rows) for pid, rows in pids.items()}
                for name, pids in self._resource_samples.items()
            },
        }

    def _write_host_logs(self) -> dict[str, Any]:
        self._runner_resource_stop.set()
        if self._runner_resource_thread is not None:
            self._runner_resource_thread.join(timeout=5)
        for name in list(self._resource_stops):
            self._halt_resource_watchers(name)
        host = self._host_summary()
        (self.run.logs / "resources-runner.json").write_text(
            json.dumps(self._runner_resource_samples, indent=2) + "\n", encoding="utf-8"
        )
        for name, pids in self._resource_samples.items():
            for pid, rows in pids.items():
                (self.run.logs / f"resources-{name}-{pid}.json").write_text(
                    json.dumps(rows, indent=2) + "\n", encoding="utf-8"
                )
        return host

    def __exit__(self, *_args: object) -> None:
        self.adapter.__exit__()
        for processes in self.processes.values():
            for _, monitor, _ in processes:
                monitor.__exit__()
        host = self._write_host_logs()
        vram = {
            "baseline": self.baseline,
            "adapter": self.adapter.summary(),
            "backends": {
                name: {
                    "status": "identified" if processes else "process_unavailable",
                    "processes": [
                        {"pid": pid, "resident": resident, **monitor.summary()} for pid, monitor, resident in processes
                    ],
                }
                for name, processes in self.processes.items()
            },
        }
        evidence = resource_evidence(vram=vram, host=host, context=self.context, limits=list(VRAM_CAVEATS))
        write_resource_evidence(self.run, evidence)
        peaks = {
            name: max(
                (p["peak_process_used_mb"] for p in backend["processes"] if p.get("peak_process_used_mb") is not None),
                default=None,
            )
            for name, backend in vram["backends"].items()
        }
        peak_line = (
            ", ".join(
                f"{name} {round(peak)} MiB" if peak is not None else f"{name} unavailable"
                for name, peak in peaks.items()
            )
            or "unavailable"
        )
        lines = [
            "# Resources",
            "",
            f"- Backend process peak VRAM: {peak_line}.",
            "- Full VRAM, RAM, CPU and SSD evidence: [resources.json](resources.json).",
            f"- Raw samples: ../logs/vram-*.jsonl and ../logs/resources-*.json. {VRAM_CAVEATS[0]}",
        ]
        (self.run.artifacts / "resources.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[RESOURCES] {self.run.artifacts / 'resources.json'}", flush=True)
