"""The Loom probe returns on the state that ends the wait, not on a timer."""

import unittest
from pathlib import Path
from typing import Any

from src.benchmarks.inference_engines import loom_probe
from src.config import project_config as project_cfg
from src.tests.shared.paths import CasePaths


def status(*states: tuple[str, str]) -> dict[str, Any]:
    return {
        "data": [
            {
                "loom": {
                    "registration": state,
                    "error": {"message": error} if error else None,
                    "preparation_duration_ns": 300,
                }
            }
            for state, error in states
        ]
    }


class RegistrationTests(unittest.TestCase):
    def test_a_failure_carries_its_message_and_duration(self):
        rows = loom_probe._registration(status(("failed", "LOWERING/045: target_mismatch")))
        self.assertEqual(rows[0].state, "failed")
        self.assertIn("target_mismatch", rows[0].error)
        self.assertAlmostEqual(rows[0].seconds, 0.0000003)

    def test_only_a_failure_or_a_full_set_of_ready_models_ends_the_wait(self):
        self.assertTrue(loom_probe._settled(loom_probe._registration(status(("failed", "boom")))))
        self.assertTrue(loom_probe._settled(loom_probe._registration(status(("ready", "")))))
        self.assertFalse(loom_probe._settled(loom_probe._registration(status(("preparing", "")))))
        self.assertFalse(loom_probe._settled([]))

    def test_a_failed_registration_is_read_once_and_returns(self):
        calls = []
        clock = iter([0.0, 0.0, 100.0])

        def read() -> dict[str, Any]:
            calls.append(1)
            return status(("failed", "boom"))

        rows = loom_probe.await_registration(read, seconds=60, sleep=lambda _: None, clock=lambda: next(clock))
        self.assertEqual(len(calls), 1)
        self.assertEqual(rows[0].state, "failed")

    def test_a_preparing_model_polls_until_the_budget_ends(self):
        calls = []
        ticks = iter([0.0] + [float(n) for n in range(1, 10)])

        def read() -> dict[str, Any]:
            calls.append(1)
            return status(("preparing", ""))

        rows = loom_probe.await_registration(read, seconds=3, sleep=lambda _: None, clock=lambda: next(ticks))
        self.assertGreater(len(calls), 1)
        self.assertEqual(rows[0].state, "preparing")


class ServeChoiceTests(unittest.TestCase):
    def test_the_wheel_server_is_preferred_when_both_are_installed(self):
        with CasePaths(__file__).temporary_directory() as folder:
            loom_root = Path(folder) / "loom"
            (loom_root / "sdk" / "bin").mkdir(parents=True)
            (loom_root / "serve").mkdir(parents=True)
            server_name = project_cfg.exe_name("loom-serve")
            wheel = loom_root / "sdk" / "bin" / server_name
            standalone = loom_root / "serve" / server_name
            wheel.write_bytes(b"exe")
            standalone.write_bytes(b"exe")
            self.assertEqual(loom_probe.serve_exe(loom_root), wheel)

    def test_the_standalone_server_is_the_fallback(self):
        with CasePaths(__file__).temporary_directory() as folder:
            loom_root = Path(folder) / "loom"
            (loom_root / "serve").mkdir(parents=True)
            standalone = loom_root / "serve" / project_cfg.exe_name("loom-serve")
            standalone.write_bytes(b"exe")
            self.assertEqual(loom_probe.serve_exe(loom_root), standalone)


if __name__ == "__main__":
    unittest.main()
