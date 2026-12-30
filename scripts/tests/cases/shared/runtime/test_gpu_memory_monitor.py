"""Shared sampled-memory reporting: missing data, stage boundaries and cleanup."""

import json
import os
import time
import unittest
from pathlib import Path

from scripts.launchers.runtime import gpu_memory
from scripts.tests.shared.paths import CasePaths


class _Counter:
    def __init__(self, samples: list[object] | None = None) -> None:
        self._samples = samples or []
        self.samples_calls = 0
        self.entered = 0
        self.exited = 0

    def __enter__(self) -> "_Counter":
        self.entered += 1
        return self

    def __exit__(self, *_args: object) -> None:
        self.exited += 1

    def samples(self) -> list[object]:
        self.samples_calls += 1
        return self._samples


class MemoryMonitorTests(unittest.TestCase):
    def test_fast_adapter_counter_is_reused_and_closed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            counter = _Counter()
            created: list[_Counter] = []

            def factory() -> _Counter:
                created.append(counter)
                return counter

            snapshot = gpu_memory.GpuMemorySnapshot(1024, None, None, adapter_id="luid_1_phys_0)")
            monitor = gpu_memory.GpuMemoryMonitor(
                None,
                Path(folder) / "fast.jsonl",
                fast_adapter=True,
                counter_factory=factory,
                counter_parser=lambda _counter: snapshot,
            )
            with monitor:
                deadline = time.monotonic() + 2
                while not monitor.samples and time.monotonic() < deadline:
                    monitor._stop.wait(0.001)
            self.assertEqual(len(created), 1)
            self.assertEqual(counter.exited, 1)
            self.assertEqual(monitor.summary()["poll_pause_s"], 0.1)
            self.assertEqual(monitor.summary()["peak_total_used_mb"], 1024)
            with self.assertRaises(ValueError):
                gpu_memory.GpuMemoryMonitor(123, Path(folder) / "bad", fast_adapter=True)

    def test_fast_process_counter_is_reused_for_the_target_pid(self):
        with CasePaths(__file__).temporary_directory() as folder:
            counter = _Counter()
            snapshot = gpu_memory.GpuMemorySnapshot(1024, 2048, 512, adapter_id="luid_1")
            calls: list[tuple[object, int]] = []

            def parser(counter_object: object, pid: int) -> gpu_memory.GpuMemorySnapshot:
                calls.append((counter_object, pid))
                return snapshot

            monitor = gpu_memory.GpuMemoryMonitor(
                42,
                Path(folder) / "process.jsonl",
                fast_process=True,
                counter_factory=lambda: counter,
                process_parser=parser,
            )
            with monitor:
                deadline = time.monotonic() + 2
                while not monitor.samples and time.monotonic() < deadline:
                    monitor._stop.wait(0.001)
            self.assertEqual(calls[0], (counter, 42))
            self.assertEqual(counter.exited, 1)
            self.assertEqual(monitor.summary()["peak_process_used_mb"], 512)
            self.assertEqual(monitor.summary()["poll_pause_s"], 0.1)
            with self.assertRaises(ValueError):
                gpu_memory.GpuMemoryMonitor(None, Path(folder) / "bad", fast_process=True)

    def test_persistent_process_counter_reads_the_target_process(self):
        from scripts.launchers.runtime.windows import gpu_memory as windows_gpu_memory

        pid = os.getpid()
        counter = _Counter(
            [
                {"Path": r"\GPU Adapter Memory(luid_1)\Dedicated Usage", "Value": 1024**3},
                {"Path": rf"\GPU Process Memory(pid_{pid}_luid_1)\Local Usage", "Value": 512 * 1024**2},
                {"Path": rf"\GPU Process Memory(pid_{pid}_luid_1)\Dedicated Usage", "Value": 3500 * 1024**2},
            ]
        )
        snapshot = windows_gpu_memory.parse_process_counter(counter, pid)
        self.assertIsNotNone(snapshot)
        assert snapshot is not None
        self.assertEqual(snapshot.used_mb, 1024)
        self.assertEqual(snapshot.process_used_mb, 512)

    def test_persistent_adapter_snapshot_reuses_one_counter(self):
        from scripts.launchers.runtime.windows import gpu_memory as windows_gpu_memory

        counter = _Counter([{"Path": r"\GPU Adapter Memory(luid_1_phys_0)\Dedicated Usage", "Value": 1024**3}])
        created: list[_Counter] = []

        def factory() -> _Counter:
            created.append(counter)
            return counter

        holder = windows_gpu_memory._CounterHolder()
        first = windows_gpu_memory.adapter_gpu_memory_snapshot(
            holder=holder, counter_factory=factory, total_mb_fn=lambda: None
        )
        second = windows_gpu_memory.adapter_gpu_memory_snapshot(
            holder=holder, counter_factory=factory, total_mb_fn=lambda: None
        )
        self.assertEqual(len(created), 1)
        self.assertEqual(counter.samples_calls, 2)
        self.assertIsNotNone(first)
        assert first is not None and second is not None
        self.assertEqual(first.used_mb, 1024)
        self.assertEqual(first.adapter_id, "luid_1_phys_0)")
        self.assertEqual(second.used_mb, 1024)

    def test_brief_peaks_and_missing_samples_are_not_reported_as_sustained(self):
        samples = [
            {"seconds": second, "stage": "measured", "memory": None if value is None else {"used_mb": value}}
            for second, value in [(0, 10000), (4, 13200), (8, 10000), (12, 13300), (16, None), (20, 13200)]
        ]
        summary = gpu_memory._sampled_usage(samples)
        self.assertEqual(summary["median_used_mb"], 13200)
        windows = summary["near_peak_windows"]
        self.assertEqual([window["sample_count"] for window in windows], [1, 1, 1])
        self.assertEqual([window["first_sample_seconds"] for window in windows], [4, 12, 20])
        self.assertEqual(windows[0]["first_sample_seconds"], windows[0]["last_sample_seconds"])

    def test_query_crossing_a_stage_boundary_is_not_a_decode_peak(self) -> None:
        monitor = gpu_memory.GpuMemoryMonitor(42, Path("unused"))
        monitor.stage = "SamplerCustomAdvanced"

        def transition() -> gpu_memory.GpuMemorySnapshot:
            monitor.stage = "VAEDecodeTiled"
            return gpu_memory.GpuMemorySnapshot(12000, None, 11000)

        monitor.samples.append(monitor._sample(transition))
        sample = monitor.samples[0]
        self.assertEqual(sample["stage"], "transition")
        self.assertEqual(sample["stage_start"], "SamplerCustomAdvanced")
        self.assertEqual(sample["stage_end"], "VAEDecodeTiled")
        self.assertNotIn("VAEDecodeTiled", monitor.summary()["stage_peaks"])

    def test_stage_peaks_and_missing_process_data(self) -> None:
        snapshots: list[gpu_memory.GpuMemorySnapshot | None] = [
            gpu_memory.GpuMemorySnapshot(8000, 16000, 7000),
            gpu_memory.GpuMemorySnapshot(12000, 16000, None),
            None,
        ]
        values = iter(snapshots)

        def next_snapshot() -> gpu_memory.GpuMemorySnapshot | None:
            return next(values)

        with CasePaths(__file__).temporary_directory() as folder:
            monitor = gpu_memory.GpuMemoryMonitor(42, Path(folder) / "vram.jsonl")
            monitor.stage = "SamplerCustomAdvanced"
            monitor.samples.append(monitor._sample(next_snapshot))
            monitor.stage = "VAEDecodeTiled"
            monitor.samples.append(monitor._sample(next_snapshot))
            monitor.samples.append(monitor._sample(next_snapshot))
            summary = monitor.summary()
            self.assertEqual(summary["available_samples"], 2)
            self.assertEqual(summary["peak_total_used_mb"], 12000)
            self.assertEqual(summary["peak_process_used_mb"], 7000)
            self.assertEqual(summary["minimum_available_mb"], 4000)
            self.assertIsNone(summary["stage_peaks"]["VAEDecodeTiled"]["process_used_mb"])

    def test_unavailable_and_disabled_are_not_zero_usage(self) -> None:
        monitor = gpu_memory.GpuMemoryMonitor(42, Path("unused"), enabled=False)
        with monitor:
            pass
        self.assertEqual(monitor.summary()["status"], "disabled")
        self.assertIsNone(monitor.summary()["peak_total_used_mb"])
        monitor.enabled = True
        self.assertEqual(monitor.summary()["status"], "unavailable")

    def test_polling_thread_records_and_stops_after_failure(self) -> None:
        """Wait only for the first injected query, not a real counter."""
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "vram.jsonl"
            monitor = gpu_memory.GpuMemoryMonitor(42, path, snapshotter=lambda _pid: None)
            with self.assertRaisesRegex(RuntimeError, "generation failed"), monitor:
                deadline = time.monotonic() + 2
                while not monitor.samples and time.monotonic() < deadline:
                    monitor._stop.wait(0.001)
                self.assertTrue(monitor.samples)
                raise RuntimeError("generation failed")
            assert monitor._thread is not None
            self.assertFalse(monitor._thread.is_alive())
            self.assertIsNone(json.loads(path.read_text(encoding="utf-8").splitlines()[0])["memory"])


if __name__ == "__main__":
    unittest.main()
