"""Capability modules run under a category budget, and a hung one is killed at its deadline."""

import sys
import tempfile
import time
import unittest
from pathlib import Path

from scripts.config import project_config as project_cfg
from scripts.tests.shared.model_free import fixture_processes
from scripts.tools import probe_runner


class ProbeRunnerTests(unittest.TestCase):
    @fixture_processes()
    def test_a_hung_command_is_killed_at_the_deadline(self):
        started = time.perf_counter()
        status = probe_runner._run([sys.executable, "-c", "import time; time.sleep(30)"], 0.2)
        self.assertEqual(status, probe_runner.TIMEOUT_STATUS)
        self.assertLess(time.perf_counter() - started, 10)

    @fixture_processes()
    def test_a_quick_command_passes_its_own_status(self):
        self.assertEqual(probe_runner._run([sys.executable, "-c", "print('ok')"], 10), 0)

    def test_a_script_target_builds_a_direct_command(self):
        script = str(project_cfg.SCRATCH_DIR / "x.py")
        self.assertEqual(probe_runner._command(None, script, ["--flag"]), [sys.executable, script, "--flag"])
        self.assertEqual(
            probe_runner._command("scripts.tools.land", None, []), [sys.executable, "-m", "scripts.tools.land"]
        )

    @fixture_processes()
    def test_a_hung_scratch_script_is_killed_at_its_deadline(self):
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as handle:
            handle.write("import time\ntime.sleep(30)\n")
            script = handle.name
        self.addCleanup(Path(script).unlink, missing_ok=True)
        started = time.perf_counter()
        status = probe_runner.main(["--script", script, "--deadline", "0.2"])
        self.assertEqual(status, probe_runner.TIMEOUT_STATUS)
        self.assertLess(time.perf_counter() - started, 10)

    def test_each_category_has_its_own_budget(self):
        self.assertEqual(probe_runner._category_for("scripts.benchmarks.llamacpp.benchmark_context_stream"), "smoke")
        self.assertEqual(probe_runner._category_for("scripts.benchmarks.llamacpp.benchmark_ngram"), "benchmark")
        self.assertEqual(probe_runner._category_for("scripts.anything.else"), "probe")
        self.assertLess(probe_runner.CATEGORY_SECONDS["smoke"], probe_runner.CATEGORY_SECONDS["benchmark"])


if __name__ == "__main__":
    unittest.main()
