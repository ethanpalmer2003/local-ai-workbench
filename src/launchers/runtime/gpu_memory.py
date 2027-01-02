"""AMD GPU memory.

- snapshots and launch-time reporting.
- the one reported VRAM measure is the per-process peak (`peak_process_used_mb`) from a pid
  monitor. Adapter totals include desktop and other processes and are poll-sampled lower bounds.
  They stay diagnostic context in evidence files, never the headline number. Host RAM and CPU
  sampling belongs to the benchmark lifecycle resources (psutil), not this module.
"""

import contextlib
import json
import re
import statistics
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, TypedDict

from src.config.shared import memory_units
from src.shared.platform import api as platform_api
from src.shared.platform.gpu_memory_types import GpuAdapterCounter, GpuMemorySnapshot


class UsageWindow(TypedDict):
    """Consecutive samples at or above the near-peak threshold."""

    first_sample_seconds: float
    last_sample_seconds: float
    sample_count: int


class UsageDistribution(TypedDict):
    """Sampled spread for one counter. Nulls mean no sample carried the value."""

    minimum_used_mb: float | None
    median_used_mb: float | None
    near_peak_threshold_mb: float | None
    near_peak_fraction: float
    near_peak_windows: list[UsageWindow]
    timing_limit: str


class StagePeak(TypedDict):
    """One named stage's peak and spread, so a load step is not read as request time."""

    total_used_mb: float | None
    process_used_mb: float | None
    usage_distribution: UsageDistribution


class MonitorSummary(TypedDict):
    """What one monitor saw: how it sampled, the peaks and the stage split."""

    status: str
    units: str
    poll_pause_s: float
    source: str
    max_query_s: float
    peak_kind: str
    samples: int
    available_samples: int
    peak_total_used_mb: float | None
    peak_process_used_mb: float | None
    minimum_available_mb: float | None
    usage_distribution: UsageDistribution
    process_usage_distribution: UsageDistribution
    stage_peaks: dict[str, StagePeak]


class GpuReportingSettings:
    query_timeout_s: float = 5
    poll_interval_s: float = 2
    stable_checks: int = 3
    stable_timeout_s: float = 180


GPU_SETTINGS = GpuReportingSettings()


@dataclass(frozen=True)
class GpuMemoryReport:
    before: GpuMemorySnapshot
    measured: GpuMemorySnapshot
    stable: bool


class GpuMemoryMonitor:
    """Sample shared OS GPU counters without blocking the generation event loop."""

    def __init__(
        self,
        pid: int | None,
        log_path: Path,
        enabled: bool = True,
        fast_adapter: bool = False,
        *,
        fast_process: bool = False,
        snapshotter: Callable[[int | None], GpuMemorySnapshot | None] | None = None,
        counter_factory: Callable[[], GpuAdapterCounter] | None = None,
        counter_parser: Callable[[GpuAdapterCounter], GpuMemorySnapshot | None] | None = None,
        process_parser: Callable[[GpuAdapterCounter, int], GpuMemorySnapshot | None] | None = None,
    ) -> None:
        if fast_adapter and pid is not None:
            raise ValueError("Persistent fast adapter sampling is adapter-only; process sampling remains separate")
        if fast_process and pid is None:
            raise ValueError("Persistent fast process sampling needs a pid")
        self.pid = pid
        self.log_path = log_path
        self.enabled = enabled
        self.fast_adapter = fast_adapter
        self.fast_process = fast_process
        self._fast_process_active = False
        self.stage = "submission"
        self.samples: list[dict[str, Any]] = []
        self.started = time.monotonic()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._snapshot = get_gpu_memory_snapshot if snapshotter is None else snapshotter
        self._counter_factory = platform_api.adapter_counter if counter_factory is None else counter_factory
        self._counter_parser = platform_api.parse_adapter_counter if counter_parser is None else counter_parser
        self._process_parser = platform_api.parse_process_counter if process_parser is None else process_parser

    def __enter__(self) -> "GpuMemoryMonitor":
        if self.enabled:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def _sample(self, reader: Callable[[], GpuMemorySnapshot | None] | None = None) -> dict[str, Any]:
        started = time.monotonic()
        stage = self.stage
        snapshot = reader() if reader else self._snapshot(self.pid)
        return {
            "seconds": time.monotonic() - self.started,
            "query_seconds": time.monotonic() - started,
            "stage": stage if stage == self.stage else "transition",
            "stage_start": stage,
            "stage_end": self.stage,
            "memory": None if snapshot is None else {**asdict(snapshot), "available_mb": snapshot.available_mb},
        }

    def _error_sample(self, error: Exception) -> dict[str, Any]:
        return {"seconds": time.monotonic() - self.started, "stage": self.stage, "memory": None, "error": str(error)}

    def _run(self) -> None:
        with self.log_path.open("w", encoding="utf-8") as stream, contextlib.ExitStack() as stack:
            reader = None
            if self.fast_adapter:
                try:
                    counter = stack.enter_context(self._counter_factory())

                    def read_counter() -> GpuMemorySnapshot | None:
                        return self._counter_parser(counter)

                    reader = read_counter
                except Exception as error:
                    sample = self._error_sample(error)
                    self.samples.append(sample)
                    stream.write(json.dumps(sample) + "\n")
                    return
            elif self.fast_process:
                try:
                    counter = stack.enter_context(self._counter_factory())
                    self._fast_process_active = True

                    def read_process() -> GpuMemorySnapshot | None:
                        return self._process_parser(counter, int(self.pid or 0))

                    reader = read_process
                except Exception:
                    reader = None
            while not self._stop.is_set():
                try:
                    sample = self._sample(reader)
                except Exception as error:
                    sample = self._error_sample(error)
                self.samples.append(sample)
                stream.write(json.dumps(sample) + "\n")
                stream.flush()
                self._stop.wait(0.1 if self.fast_adapter or self._fast_process_active else GPU_SETTINGS.poll_interval_s)

    def summary(self) -> MonitorSummary:
        valid = [sample for sample in self.samples if sample["memory"] is not None]

        def peak(samples: list[dict[str, Any]], field: str) -> float | None:
            values = [sample["memory"][field] for sample in samples if sample["memory"][field] is not None]
            return max(values) if values else None

        available = [
            sample["memory"]["available_mb"] for sample in valid if sample["memory"]["available_mb"] is not None
        ]
        return {
            "status": "disabled" if not self.enabled else "sampled" if valid else "unavailable",
            "units": "MiB (existing *_mb field names)",
            "poll_pause_s": 0.1 if self.fast_adapter or self._fast_process_active else GPU_SETTINGS.poll_interval_s,
            "source": (
                platform_api.adapter_counter_source()
                if self.fast_adapter
                else platform_api.process_counter_source()
                if self._fast_process_active
                else "platform snapshot"
            ),
            "max_query_s": max((sample.get("query_seconds", 0.0) for sample in self.samples), default=0.0),
            "peak_kind": "sampled lower bound; query time is additional to the poll pause",
            "samples": len(self.samples),
            "available_samples": len(valid),
            "peak_total_used_mb": peak(valid, "used_mb"),
            "peak_process_used_mb": peak(valid, "process_used_mb"),
            "minimum_available_mb": min(available) if available else None,
            "usage_distribution": _sampled_usage(self.samples),
            "process_usage_distribution": _sampled_usage(self.samples, "process_used_mb"),
            "stage_peaks": {
                stage: {
                    "total_used_mb": peak([s for s in valid if s["stage"] == stage], "used_mb"),
                    "process_used_mb": peak([s for s in valid if s["stage"] == stage], "process_used_mb"),
                    "usage_distribution": _sampled_usage([s for s in self.samples if s["stage"] == stage]),
                }
                for stage in dict.fromkeys(sample["stage"] for sample in valid)
            },
        }


def _sampled_usage(samples: list[dict[str, Any]], field: str = "used_mb") -> UsageDistribution:
    values = [
        sample["memory"][field]
        for sample in samples
        if sample.get("memory") is not None and sample["memory"].get(field) is not None
    ]
    threshold = max(values) * 0.95 if values else None
    windows: list[UsageWindow] = []
    current: UsageWindow | None = None
    for sample in samples:
        memory = sample.get("memory")
        if memory is None or memory.get(field) is None or threshold is None or memory[field] < threshold:
            current = None
            continue
        if current is None:
            current = {
                "first_sample_seconds": sample["seconds"],
                "last_sample_seconds": sample["seconds"],
                "sample_count": 0,
            }
            windows.append(current)
        current["last_sample_seconds"] = sample["seconds"]
        current["sample_count"] += 1
    return {
        "minimum_used_mb": min(values) if values else None,
        "median_used_mb": statistics.median(values) if values else None,
        "near_peak_threshold_mb": threshold,
        "near_peak_fraction": 0.95,
        "near_peak_windows": windows,
        "timing_limit": "Consecutive samples at >=95% of sampled peak; sample spans are not continuous-duration measurements. "
        "Missing samples break windows. Query time adds to poll pause.",
    }


_BUFFER_LINE = re.compile(r"^\S+:\s+(\S+)\s+(?:model|KV|compute) buffer size\s*=\s*([\d.]+)\s*MiB", re.IGNORECASE)


def _parse_koboldcpp_buffer_report(log_path: str) -> dict[str, float]:
    """Sum koboldcpp's own startup-log buffer-size lines (model, KV and compute) per device.

    The loader declares what it allocated, deterministically tied to config (moecpu, gpulayers,
    context size, and the rest). This differs from the OS-level GPU counter snapshot, which also
    picks up driver overhead, other processes and polling-timing noise.
    """
    totals: dict[str, float] = {}
    try:
        with open(log_path, encoding="utf-8", errors="replace") as log_file:
            text = log_file.read()
    except OSError:
        return totals
    for line in text.splitlines():
        match = _BUFFER_LINE.match(line.strip())
        if match:
            device, mib = match.group(1), float(match.group(2))
            totals[device] = totals.get(device, 0.0) + mib
    return totals


def parse_memory_mb(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value) / (1024 * 1024)
    if not isinstance(value, str):
        return None
    parts = value.strip().upper().split()
    if len(parts) != 2:
        return None
    try:
        amount = float(parts[0])
    except ValueError:
        return None
    multipliers = {"B": 1 / (1024 * 1024), "KB": 1 / 1024, "MB": 1.0, "GB": 1024.0}
    multiplier = multipliers.get(parts[1])
    return amount * multiplier if multiplier is not None else None


def get_gpu_memory_snapshot(pid: int | None = None) -> GpuMemorySnapshot | None:
    """The target snapshot of adapter and optional process GPU memory."""
    return platform_api.gpu_memory_snapshot(pid)


def get_adapter_snapshot() -> GpuMemorySnapshot | None:
    """Adapter-only snapshot from the target persistent counter when it provides one."""
    return platform_api.adapter_gpu_memory_snapshot()


def get_igpu_snapshot() -> GpuMemorySnapshot | None:
    """Integrated GPU total usage when the target exposes a secondary adapter."""
    return platform_api.igpu_memory_snapshot()


def _poll_vram_until_stable(before: GpuMemorySnapshot, pid: int) -> tuple[GpuMemorySnapshot, bool] | None:
    last = current = before
    stable = 0
    deadline = time.monotonic() + GPU_SETTINGS.stable_timeout_s
    while time.monotonic() < deadline:
        time.sleep(GPU_SETTINGS.poll_interval_s)
        current = get_gpu_memory_snapshot(pid)
        if current is None:
            return None
        if abs(current.used_mb - last.used_mb) < 50:
            stable += 1
            if stable >= GPU_SETTINGS.stable_checks:
                break
        else:
            stable = 0
        last = current
    return current, stable >= GPU_SETTINGS.stable_checks


def _mib_text(value: float) -> str:
    """A MiB snapshot count in the one configured memory unit."""
    return memory_units.format_memory(value * 1024**2, decimals=1)


def report_vram_usage(
    tag: str,
    pid: int,
    before: GpuMemorySnapshot | None,
    log_file: str | None = None,
    *,
    poll: Callable[[GpuMemorySnapshot, int], tuple[GpuMemorySnapshot, bool] | None] | None = None,
) -> GpuMemoryReport | None:
    if before is None:
        print(f"[{tag}] VRAM unavailable: no snapshot at launch")
        return None

    result = (_poll_vram_until_stable if poll is None else poll)(before, pid)
    if result is None:
        print(f"[{tag}] VRAM unavailable: unreadable after load")
        return None
    current, is_stable = result
    status = "stable" if is_stable else "timeout"
    delta = _mib_text(current.used_mb - before.used_mb)
    if current.process_used_mb is None:
        process = "process: unavailable"
    elif current.other_ai_mb is not None and current.other_non_ai_mb is not None:
        process = (
            f"process: {_mib_text(current.process_used_mb)}; "
            f"other AI: {_mib_text(current.other_ai_mb)}; "
            f"other non-AI: {_mib_text(current.other_non_ai_mb)}"
        )
    else:
        other_used = current.other_used_mb
        process = (
            "process: unavailable"
            if other_used is None
            else f"process: {_mib_text(current.process_used_mb)}; other: {_mib_text(other_used)}"
        )
    available = "" if current.available_mb is None else f"; available: {_mib_text(current.available_mb)}"

    reported = ""
    if log_file:
        totals = _parse_koboldcpp_buffer_report(log_file)
        if totals:
            parts = "; ".join(f"{device}: {_mib_text(mib)}" for device, mib in sorted(totals.items()))
            reported = f"; reported (from log): {parts}"

    measured = f"system allocation change ~{delta}; allocated: {_mib_text(current.used_mb)}"
    print(f"[{tag}] GPU memory measured ({status}): {measured}{available}; {process}{reported}")
    return GpuMemoryReport(before, current, is_stable)


def report_vram_usage_async(tag: str, pid: int, before: GpuMemorySnapshot | None, log_file: str | None = None) -> None:
    threading.Thread(target=report_vram_usage, args=(tag, pid, before, log_file), daemon=True).start()
