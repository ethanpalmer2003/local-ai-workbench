"""Identical benchmark arms are refused unless the caller explicitly asks to rerun."""

import unittest
from pathlib import Path

from scripts.benchmarks.shared import rerun
from scripts.tests.shared.paths import CasePaths


class RerunGuardTests(unittest.TestCase):
    def test_identical_measurement_is_refused_until_rerun(self):
        with CasePaths(__file__).temporary_directory() as folder:
            path = Path(folder) / "reruns.json"
            settings = {"engine": "endpoint", "model": "qwen4", "repeats": 5}
            rerun.record("reference", settings, path=path)
            with self.assertRaises(SystemExit) as caught:
                rerun.check("reference", settings, path=path)
            self.assertIn("--rerun", str(caught.exception))
            rerun.check("reference", settings, rerun=True, path=path)
            rerun.check("reference", {**settings, "repeats": 1}, path=path)
