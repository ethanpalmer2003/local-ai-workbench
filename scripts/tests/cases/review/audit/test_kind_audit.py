"""The kind audit flags writer leaks and live probes filed as tests, and spares unit tests."""

import unittest
from pathlib import Path

from scripts.review.audit import kind_audit


class KindAuditTests(unittest.TestCase):
    def test_a_benchmark_writer_inside_tests_is_flagged(self):
        found = kind_audit._findings_for(Path("tests/cases/shared/runner.py"), "x = BenchmarkPaths(s)")
        self.assertEqual(len(found), 1)
        self.assertIn("benchmark writer inside the test tree", found[0])

    def test_a_test_writer_inside_benchmarks_is_flagged(self):
        found = kind_audit._findings_for(Path("benchmarks/llamacpp/runner.py"), "x = CasePaths(s).new_run()")
        self.assertEqual(len(found), 1)
        self.assertIn("test writer inside the benchmark tree", found[0])

    def test_a_live_case_in_a_test_folder_is_flagged(self):
        text = "run = CasePaths(__file__).new_run()\nrequire_native_execution('x')"
        found = kind_audit._findings_for(Path("tests/cases/audiocpp/live_check.py"), text)
        self.assertEqual(len(found), 1)
        self.assertIn("live probe by nature filed as a test", found[0])

    def test_a_live_case_in_probes_is_clean(self):
        text = "run = CasePaths(__file__).new_run()\nrequire_native_execution('x')"
        self.assertEqual(kind_audit._findings_for(Path("tests/cases/probes/live_check.py"), text), [])

    def test_a_unit_shaped_file_in_probes_is_flagged(self):
        found = kind_audit._findings_for(Path("tests/cases/probes/helper.py"), "VALUE = 1\n")
        self.assertEqual(len(found), 1)
        self.assertIn("unit-shaped file inside probes", found[0])

    def test_a_subprocess_probe_in_probes_is_clean(self):
        text = "native = subprocess.run(command, capture_output=True)"
        self.assertEqual(kind_audit._findings_for(Path("tests/cases/probes/asr/file_diagnostic.py"), text), [])

    def test_suite_drivers_are_exempt(self):
        text = "run = CasePaths(__file__).new_run()\nrequire_native_execution('x')"
        self.assertEqual(kind_audit._findings_for(Path("tests/cases/suites/live_frameworks.py"), text), [])

    def test_a_temporary_directory_user_is_not_a_run_writer(self):
        text = "with CasePaths(__file__).temporary_directory() as folder:\n    subprocess.run(['git', 'init'])"
        self.assertEqual(kind_audit._findings_for(Path("tests/cases/suites/behaviors.py"), text), [])

    def test_a_module_that_no_longer_imports_is_reported(self):
        class Failed:
            returncode = 1
            stderr = "ImportError: cannot import name retired_thing"
            stdout = ""

        found = kind_audit._import_findings(["scripts.tests.cases.probes.x"], run=lambda *a, **k: Failed())
        self.assertEqual(len(found), 1)
        self.assertIn("import failed", found[0])
        self.assertIn("retired_thing", found[0])

    def test_a_module_that_imports_cleanly_is_not_reported(self):
        class Clean:
            returncode = 0
            stderr = ""
            stdout = ""

        self.assertEqual(kind_audit._import_findings(["scripts.tests.cases.probes.x"], run=lambda *a, **k: Clean()), [])

    def test_unit_test_files_are_never_flagged(self):
        text = "run = CasePaths(__file__).new_run()\nBenchmarkPaths(s)\nrequire_native_execution('x')"
        self.assertEqual(kind_audit._findings_for(Path("tests/cases/shared/test_windows_paths.py"), text), [])


if __name__ == "__main__":
    unittest.main()
