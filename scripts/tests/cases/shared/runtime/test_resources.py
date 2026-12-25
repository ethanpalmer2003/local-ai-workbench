"""Resource telemetry preserves phase boundaries, missing values and owned RAM guards."""

import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import psutil

from scripts.launchers.runtime import resources
from scripts.tests.shared.process_fixtures import running_process


class _Gpu:
    def __init__(self, summary: dict[str, object]) -> None:
        self.summary_value = summary
        self.entered = 0

    def __enter__(self) -> "_Gpu":
        self.entered += 1
        return self

    def __exit__(self, *_args: object) -> bool:
        return False

    def summary(self) -> dict[str, object]:
        return dict(self.summary_value)


def _sampled_target() -> tuple[object, MagicMock, MagicMock]:
    process, target, stop = running_process(pid=123), MagicMock(), MagicMock()
    stop.is_set.side_effect = [False, True]
    target.cpu_times.return_value = SimpleNamespace(user=1, system=0)
    target.io_counters.return_value = SimpleNamespace(read_bytes=0, write_bytes=0)
    target.memory_info.return_value = SimpleNamespace(rss=100, vms=200)
    target.oneshot.return_value.__enter__.return_value = target
    return process, target, stop


def _sampler(
    target: object,
    *,
    cpu_count: Callable[[], int | None] | None = None,
    process: Callable[[int], object] | None = None,
    virtual_memory: Callable[[], Any] | None = None,
) -> resources._SamplerSources:
    return resources._SamplerSources(
        cpu_count=(lambda: 16) if cpu_count is None else cpu_count,
        process=(lambda _pid: target) if process is None else process,
        cpu_percent=lambda *_args, **_kwargs: 30,
        virtual_memory=(
            (lambda: SimpleNamespace(total=64 * 2**30, available=2**29, percent=98))
            if virtual_memory is None
            else virtual_memory
        ),
        disk_io_counters=lambda: None,
        disk_usage=lambda _path: SimpleNamespace(total=2 * 2**30, used=2**30, free=2**30, percent=50),
        no_such_process=psutil.NoSuchProcess,
        error=psutil.Error,
    )


class ResourceTests(unittest.TestCase):
    def test_owned_monitor_preserves_unknown_gpu_and_summarizes_after_failure(self):
        gpu = _Gpu({"peak_process_used_mb": None})
        created: list[tuple[int, Path]] = []

        def factory(pid: int, path: Path) -> _Gpu:
            created.append((pid, path))
            return gpu

        with (
            self.assertRaisesRegex(RuntimeError, "fixture"),
            resources.monitor_process(
                running_process(pid=123), Path("unused.jsonl"), monitor_factory=factory, watcher=lambda *_args: None
            ) as result,
        ):
            raise RuntimeError("fixture")
        self.assertEqual(created, [(123, Path("unused.jsonl"))])
        self.assertEqual(result["gpu"]["peak_process_used_mb"], None)
        self.assertEqual(result["pid"], 123)
        self.assertEqual(result["cpu_ram"]["whole_run"]["process_rss_bytes"]["maximum"], None)

    def test_owned_monitor_reports_a_guard_abort_in_its_summary(self):
        gpu = _Gpu({})

        def sample_once(process, stop, samples, deadline, phase):
            samples.append({"phase": "resident", "abort": "Available RAM below 1 GiB"})

        with resources.monitor_process(
            running_process(pid=123), Path("unused.jsonl"), monitor_factory=lambda *_args: gpu, watcher=sample_once
        ) as result:
            pass
        self.assertEqual(result["guard_abort"], "Available RAM below 1 GiB")

    def test_short_process_exit_before_sampling_is_unavailable(self):
        def missing_process(pid: int) -> object:
            raise psutil.NoSuchProcess(pid)

        samples = []
        fake = _sampler(SimpleNamespace(), process=missing_process, cpu_count=lambda: 1)
        resources.watch_resources(
            running_process(pid=123), threading.Event(), samples, time.monotonic() + 1, sampler=fake
        )
        self.assertEqual(samples, [])

    def test_low_free_ram_never_aborts_the_owned_process(self):
        process, target, stop = _sampled_target()
        samples: list[dict[str, object]] = []
        kills: list[int] = []
        fake = _sampler(target, virtual_memory=lambda: SimpleNamespace(total=64 * 2**30, available=2**29, percent=99))
        resources.watch_resources(process, stop, samples, time.monotonic() + 60, sampler=fake, kill=kills.append)
        self.assertEqual(kills, [])
        self.assertNotIn("abort", samples[0])
        self.assertNotIn("minimum_free_ram_gib", resources.summarize_resources(samples)["guards"])

    def test_phase_summary_keeps_missing_data_and_counter_reset_unknown(self):
        rows = [
            {"phase": "startup", "process_cpu_percent_machine": 90, "system_disk_read_bytes": 100},
            {
                "phase": "measured",
                "process_cpu_percent_machine": 10,
                "system_disk_read_bytes": 200,
                "process_io_read_bytes": 50,
            },
            {
                "phase": "measured",
                "process_cpu_percent_machine": 20,
                "system_disk_read_bytes": 200,
                "process_io_read_bytes": 20,
            },
        ]
        result = resources.summarize_resources(rows)["phases"]["measured"]
        self.assertEqual(result["process_cpu_percent_machine"]["median"], 15)
        self.assertEqual(result["system_disk_read_bytes_delta"], 0)
        self.assertIsNone(result["process_io_read_bytes_delta"])
        self.assertIsNone(result["process_rss_bytes"]["maximum"])

    def test_snapshot_records_ram_cpu_and_ssd(self):
        target = MagicMock()
        target.memory_info.return_value = SimpleNamespace(rss=4096, vms=8192)
        snapshot = resources.resource_snapshot(Path("unused"), sampler=_sampler(target))
        self.assertEqual(snapshot["ram"]["total_gib"], 64)
        self.assertEqual(snapshot["ram"]["available_gib"], 0.5)
        self.assertEqual(snapshot["ram"]["percent"], 98)
        self.assertEqual(snapshot["cpu"]["logical_cpus"], 16)
        self.assertEqual(snapshot["cpu"]["percent"], 30)
        self.assertEqual(snapshot["ssd"]["free_gib"], 1)
        self.assertEqual(snapshot["ssd"]["used_gib"], 1)
        self.assertEqual(snapshot["ssd"]["percent"], 50)
        self.assertEqual(snapshot["process"]["rss_bytes"], 4096)

    def test_watcher_records_ram_and_ssd_capacity(self):
        process, target, stop = _sampled_target()
        samples: list[dict[str, object]] = []
        resources.watch_resources(
            process, stop, samples, time.monotonic() + 60, sampler=_sampler(target), kill=lambda _pid: None
        )
        sample = samples[0]
        self.assertEqual(sample["system_ram_total_gib"], 64)
        self.assertEqual(sample["available_gib"], 0.5)
        self.assertEqual(sample["disk_free_gib"], 1)
        self.assertEqual(sample["process_rss_bytes"], 100)
        summary = resources.summarize_resources(samples)["whole_run"]
        self.assertEqual(summary["available_gib"]["minimum"], 0.5)
        self.assertEqual(summary["disk_free_gib"]["median"], 1)
        self.assertEqual(summary["process_rss_bytes"]["maximum"], 100)

    def test_the_deadline_stops_only_the_owned_process_and_does_not_invent_cpu_sample(self):
        process, target = running_process(pid=123), MagicMock()
        target.cpu_times.return_value = SimpleNamespace(user=1, system=0.5)
        target.io_counters.return_value = SimpleNamespace(read_bytes=10, write_bytes=5)
        target.memory_info.return_value = SimpleNamespace(rss=100)
        target.oneshot.return_value.__enter__.return_value = target
        samples: list[dict[str, object]] = []
        kills: list[int] = []
        resources.watch_resources(
            process,
            threading.Event(),
            samples,
            time.monotonic() - 1,
            lambda: "startup",
            sampler=_sampler(target),
            kill=kills.append,
        )
        self.assertEqual(kills, [123])
        self.assertIn("abort", samples[0])
        self.assertIsNone(samples[0]["process_cpu_percent_machine"])
        self.assertIsNone(samples[0]["system_disk_read_bytes"])
