"""Swap probe ownership and failure cleanup without model inference."""

import unittest
from pathlib import Path

from scripts.launchers.runtime.gpu_memory import GpuMemoryMonitor
from scripts.tests.cases.probes.koboldcpp import kobold_image_swap as swap
from scripts.tests.shared.paths import CasePaths, RunPaths
from scripts.tests.shared.process_fixtures import running_process

IMAGE_ARGS = ("--backend", "Vulkan0,te=cpu", "--vae-tiling", "--vae-tile-size", "512x512")


class SwapTests(unittest.TestCase):
    def test_stop_targets_only_the_recorded_owned_worker(self):
        with CasePaths(__file__).temporary_directory() as folder:
            paths = RunPaths(Path(folder))
            paths.create()
            kills: list[int] = []
            probe = swap.SwapProbe(
                paths,
                {},
                image_args_fn=lambda: IMAGE_ARGS,
                kill_fn=kills.append,
                listening_fn=lambda _port: False,
                sleep_fn=lambda _seconds: None,
            )
            probe.active["audio"] = running_process(pid=123)
            probe.stop_backend("audio", "audio-stop")
            self.assertEqual(kills, [123])
            self.assertNotIn("audio", probe.active)

    def test_request_failure_records_failure_and_cleans_all_owned_workers(self):
        class FailingProbe(swap.SwapProbe):
            def guard(self) -> None:
                pass

            def start_backend(self, backend: str, label: str) -> None:
                pass

            def speech(self, label: str) -> None:
                raise RuntimeError("speech failed")

        with CasePaths(__file__).temporary_directory() as folder:
            paths = RunPaths(Path(folder))
            paths.create()
            kills: list[int] = []
            memory = GpuMemoryMonitor(None, paths.logs / "vram.jsonl", enabled=False)
            probe = FailingProbe(
                paths,
                {},
                image_args_fn=lambda: IMAGE_ARGS,
                kill_fn=kills.append,
                listening_fn=lambda _port: False,
                sleep_fn=lambda _seconds: None,
                memory=memory,
            )
            probe.owned.append(running_process(pid=123))
            probe.report["native_pids"] = {"kobold-start": 456}
            with self.assertRaisesRegex(RuntimeError, "speech failed"):
                probe.run(1)
            self.assertEqual(kills, [123])
            self.assertEqual(probe.report["status"], "failed")
            self.assertTrue(probe.stop.is_set())


if __name__ == "__main__":
    unittest.main()
