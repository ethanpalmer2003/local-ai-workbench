"""The retest sets separate working engines from broken ones. Broken is the default."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.benchmarks.inference_engines import retest_llm_engines as retest


class RetestSelectionTests(unittest.TestCase):
    def test_broken_is_the_default_set(self):
        self.assertEqual([row.key for row in retest._selected("broken")], ["hrx", "loom"])

    def test_working_set_covers_every_working_engine(self):
        self.assertEqual(
            [row.key for row in retest._selected("working")], ["llamacpp", "strata-avalon", "lemonade-kobold"]
        )

    def test_all_keeps_the_roster_order(self):
        self.assertEqual([row.key for row in retest._selected("all")], [row.key for row in retest.RETESTS])

    def test_an_unknown_set_is_refused(self):
        with self.assertRaises(ValueError):
            retest._selected("blocked")


class RetestRunTests(unittest.TestCase):
    def test_a_zero_exit_is_a_pass(self):
        row = retest.Retest("check", "Check", "working", (sys.executable, "-c", "print('ok')"))
        with (
            TemporaryDirectory() as folder,
            patch.object(retest.subprocess, "run", return_value=SimpleNamespace(returncode=0)),
        ):
            result = retest._run_command(row, Path(folder))
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["exit_code"], 0)

    def test_a_nonzero_exit_is_a_failure(self):
        row = retest.Retest("check", "Check", "working", (sys.executable, "-c", "raise SystemExit(3)"))
        with (
            TemporaryDirectory() as folder,
            patch.object(retest.subprocess, "run", return_value=SimpleNamespace(returncode=3)),
        ):
            result = retest._run_command(row, Path(folder))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["exit_code"], 3)

    def test_the_plan_prints_without_running(self):
        self.assertEqual(retest.main(["--check"]), 0)


if __name__ == "__main__":
    unittest.main()
