"""Resource telemetry preserves phase boundaries, missing values and owned RAM guards."""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from scripts.launchers.runtime import resources
from scripts.tests.shared.process_fixtures import running_process


class ResourceTests(unittest.TestCase):
    def test_owned_monitor_preserves_unknown_gpu_and_summarizes_after_failure(self):
        from pathlib import Path

        gpu = MagicMock()
        gpu.summary.return_value = {"peak_process_used_mb": None}
        with (
            patch("scripts.launchers.runtime.resources.GpuMemoryMonitor", return_value=gpu) as factory,
            patch.object(resources, "watch_resources"),
            self.assertRaisesRegex(RuntimeError, "fixture"),
            resources.monitor_process(running_process(pid=123), Path("unused.jsonl")) as result,
        ):
            raise RuntimeError("fixture")
        factory.assert_called_once_with(123, Path("unused.jsonl"))
        self.assertEqual(result["gpu"]["peak_process_used_mb"], None)
        self.assertEqual(result["pid"], 123)
        self.assertEqual(result["cpu_ram"]["whole_run"]["process_rss_bytes"]["maximum"], None)

    def test_owned_monitor_reports_a_guard_abort_in_its_summary(self):
        from pathlib import Path

        gpu = MagicMock()
        gpu.summary.return_value = {}

        def sample_once(process, stop, samples, deadline, phase):
            samples.append({"phase": "resident", "abort": "Available RAM below 1 GiB"})

        with (
            patch("scripts.launchers.runtime.resources.GpuMemoryMonitor", return_value=gpu),
            patch.object(resources, "watch_resources", side_effect=sample_once),
            resources.monitor_process(running_process(pid=123), Path("unused.jsonl")) as result,
        ):
            pass
        self.assertEqual(result["guard_abort"], "Available RAM below 1 GiB")

    def test_short_process_exit_before_sampling_is_unavailable(self):
        import psutil

        samples = []
        with patch("psutil.Process", side_effect=psutil.NoSuchProcess(123)):
            resources.watch_resources(running_process(pid=123), threading.Event(), samples, time.monotonic() + 1)
        self.assertEqual(samples, [])

    def test_low_free_ram_never_aborts_the_owned_process(self):
        process, target, stop = running_process(pid=123), MagicMock(), MagicMock()
        stop.is_set.side_effect = [False, True]
        target.cpu_times.return_value = SimpleNamespace(user=1, system=0)
        target.io_counters.return_value = SimpleNamespace(read_bytes=0, write_bytes=0)
        target.memory_info.return_value = SimpleNamespace(rss=100)
        samples = []
        with (
            patch("psutil.Process", return_value=target),
            patch("psutil.virtual_memory", return_value=SimpleNamespace(available=2**29, percent=99)),
            patch("psutil.disk_io_counters", return_value=None),
            patch.object(resources.launch_util, "kill_process_tree") as kill,
        ):
            resources.watch_resources(process, stop, samples, time.monotonic() + 60)
        kill.assert_not_called()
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

    def test_the_deadline_stops_only_the_owned_process_and_does_not_invent_cpu_sample(self):
        process, target = running_process(pid=123), MagicMock()
        target.cpu_times.return_value = SimpleNamespace(user=1, system=0.5)
        target.io_counters.return_value = SimpleNamespace(read_bytes=10, write_bytes=5)
        target.memory_info.return_value = SimpleNamespace(rss=100)
        target.oneshot.return_value.__enter__.return_value = target
        samples = []
        with (
            patch("psutil.Process", return_value=target),
            patch("psutil.cpu_count", return_value=16),
            patch("psutil.cpu_percent", return_value=30),
            patch("psutil.virtual_memory", return_value=SimpleNamespace(available=2**29, percent=98)),
            patch("psutil.disk_io_counters", return_value=None),
            patch.object(resources.launch_util, "kill_process_tree") as kill,
        ):
            resources.watch_resources(process, threading.Event(), samples, time.monotonic() - 1, lambda: "startup")
        kill.assert_called_once_with(123)
        self.assertIn("abort", samples[0])
        self.assertIsNone(samples[0]["process_cpu_percent_machine"])
        self.assertIsNone(samples[0]["system_disk_read_bytes"])
