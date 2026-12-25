"""Resource evidence survives benchmark failures and preserves unavailable counters."""

import json
import unittest
from pathlib import Path

from scripts.benchmarks.shared import resources
from scripts.launchers.runtime.gpu_memory import GpuMemorySnapshot
from scripts.tests.shared.paths import CasePaths, RunPaths


class _Monitor:
    def __init__(self, pid: int | None, _trace: Path, **_kwargs: object) -> None:
        self.pid = pid
        self.stage = "startup"
        self.entered = 0
        self.exited = 0
        self.result: dict[str, object] = {"status": "sampled", "peak_total_used_mb": 2400}

    def __enter__(self) -> "_Monitor":
        self.entered += 1
        return self

    def __exit__(self, *_args: object) -> bool:
        self.exited += 1
        return False

    def summary(self) -> dict[str, object]:
        return dict(self.result)


class _WatcherThread:
    def join(self, timeout: float | None = None) -> None:
        del timeout


def _fake_watcher(*_args: object, **_kwargs: object) -> _WatcherThread:
    return _WatcherThread()


class BenchmarkResourcesTests(unittest.TestCase):
    def test_stage_process_and_failure_evidence_are_saved(self):
        snapshot = GpuMemorySnapshot(2000, 16000, 500)
        monitors: list[_Monitor] = []

        def make_monitor(pid: int | None, trace: Path, **kwargs: object) -> _Monitor:
            monitor = _Monitor(pid, trace, **kwargs)
            monitors.append(monitor)
            return monitor

        with CasePaths(__file__).temporary_directory() as folder:
            run = RunPaths(Path(folder))
            run.create()
            run.write_report({"name": "fake", "category": "regression", "status": "failed"})
            with (
                self.assertRaisesRegex(ValueError, "generation failed"),
                resources.BenchmarkResources(
                    run,
                    {"test": "mocked"},
                    snapshot_provider=lambda *_args: snapshot,
                    monitor_factory=make_monitor,
                    resource_watcher=_fake_watcher,
                ) as memory,
            ):
                memory.watch_backend("audio", [42])
                memory.stage = "speech"
                self.assertEqual([monitor.stage for monitor in monitors], ["speech", "speech"])
                raise ValueError("generation failed")
            saved = json.loads((run.artifacts / "resources.json").read_text())
            self.assertEqual(saved["execution_context"], {"test": "mocked"})
            self.assertEqual(saved["vram"]["baseline"]["used_mb"], 2000)
            self.assertEqual(saved["vram"]["backends"]["audio"]["processes"][0]["resident"]["process_used_mb"], 500)
            self.assertEqual(saved["vram"]["backends"]["audio"]["processes"][0]["pid"], 42)
            self.assertEqual(set(saved["host"]), {"runner", "backends"})
            self.assertTrue((run.artifacts / "resources.md").exists())
            self.assertFalse((run.artifacts / "vram.json").exists())
            report = json.loads((run.artifacts / "report.json").read_text())
            self.assertEqual(report["resources_file"], "resources.json")
            self.assertNotIn("vram_file", report)
            self.assertEqual([monitor.exited for monitor in monitors], [1, 1])

    def test_low_free_vram_still_records_without_refusing(self):
        snapshot = GpuMemorySnapshot(15500, 16000, None)
        monitor = _Monitor(None, Path("unused"))
        monitor.result = {"status": "sampled", "peak_total_used_mb": 15500}
        with CasePaths(__file__).temporary_directory() as folder:
            run = RunPaths(Path(folder))
            run.create()
            with resources.BenchmarkResources(
                run,
                {},
                snapshot_provider=lambda *_args: snapshot,
                monitor_factory=lambda *_args, **_kwargs: monitor,
                resource_watcher=_fake_watcher,
            ):
                pass
            saved = json.loads((run.artifacts / "resources.json").read_text())
        self.assertEqual(monitor.entered, 1)
        self.assertEqual(saved["vram"]["baseline"]["used_mb"], 15500)

    def test_missing_counter_and_process_are_explicit(self):
        monitor = _Monitor(None, Path("unused"))
        monitor.result = {"status": "unavailable", "peak_total_used_mb": None}
        with CasePaths(__file__).temporary_directory() as folder:
            run = RunPaths(Path(folder))
            run.create()
            with resources.BenchmarkResources(
                run,
                {},
                snapshot_provider=lambda *_args: None,
                monitor_factory=lambda *_args, **_kwargs: monitor,
                resource_watcher=_fake_watcher,
            ) as memory:
                memory.watch_backend("audio", [])
            saved = json.loads((run.artifacts / "resources.json").read_text())
            self.assertIsNone(saved["vram"]["baseline"])
            self.assertIsNone(saved["vram"]["adapter"]["peak_total_used_mb"])
            self.assertEqual(saved["vram"]["backends"]["audio"]["status"], "process_unavailable")


if __name__ == "__main__":
    unittest.main()
