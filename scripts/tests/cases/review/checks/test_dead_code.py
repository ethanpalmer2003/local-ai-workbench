"""The dead-code section keeps deletion-shaped findings and drops names something outside reads."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review.checks import dead_code
from scripts.review.checks.dead_code import findings
from scripts.shared.io.paths import display_path
from scripts.tests.shared.paths import CasePaths


class FindingTests(unittest.TestCase):
    def test_a_function_and_a_class_with_no_reader_are_reported(self):
        output = (
            "scripts/x.py:4: unused function 'orphan' (60% confidence)\n"
            "scripts/x.py:9: unused class 'Leftover' (60% confidence)\n"
        )
        self.assertEqual(len(findings(output)), 2)

    def test_protocol_attributes_methods_and_variables_are_not_reported(self):
        output = (
            "scripts/x.py:4: unused attribute 'close_connection' (60% confidence)\n"
            "scripts/x.py:8: unused method 'do_GET' (60% confidence)\n"
            "scripts/config/models/ids.py:7: unused variable 'ASR_WHISPERCPP_BASE' (60% confidence)\n"
        )
        self.assertEqual(findings(output), [])

    def test_unreachable_code_is_reported(self):
        output = "scripts/x.py:5: unreachable code after 'return' (100% confidence)\n"
        self.assertEqual(len(findings(output)), 1)

    def test_a_test_class_is_read_by_the_registry_not_by_an_import(self):
        output = (
            "scripts/tests/cases/shared/gate/test_example.py:9: unused class 'ExampleTests' (60% confidence)\n"
            "scripts/tests/cases/shared/gate/test_example.py:20: unused function 'helper' (60% confidence)\n"
        )
        self.assertEqual(findings(output), [output.splitlines()[1].strip()])


class ScopedSkipTests(unittest.TestCase):
    def verdict(self, before: str, after: str) -> bool:
        with CasePaths(__file__).temporary_directory() as folder:
            root = Path(folder)
            (root / "module.py").write_text(after, encoding="utf-8")
            with patch.object(dead_code, "git_text_or_none", return_value=before):
                return dead_code.verdict_cannot_change(["module.py"], root)

    def test_a_body_edit_that_names_the_same_things_cannot_move_the_verdict(self):
        self.assertTrue(self.verdict("def f():\n    return 1\n", "def f():\n    return 2\n"))

    def test_a_removed_call_can_orphan_a_definition(self):
        self.assertFalse(self.verdict("def f():\n    return g()\n", "def f():\n    return 1\n"))

    def test_a_new_import_can_arrive_unused(self):
        self.assertFalse(self.verdict("def f():\n    return 1\n", "import os\n\n\ndef f():\n    return 1\n"))

    def test_missing_upstream_or_an_empty_change_set_runs_the_scan(self):
        self.assertFalse(self.verdict("", "def f():\n    return 1\n"))
        self.assertFalse(dead_code.verdict_cannot_change([]))

    def test_the_scoped_entry_point_skips_and_says_why(self):
        with (
            patch.object(dead_code, "verdict_cannot_change", return_value=True),
            patch.object(dead_code, "main") as run,
        ):
            self.assertEqual(dead_code.scoped(["module.py"]), 0)
        run.assert_not_called()

    def test_a_config_no_reader_names_is_reported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            orphan = root / "dead.json"
            orphan.write_text("{}", encoding="utf-8")
            reader = root / "server.py"
            reader.write_text("open('other.json')\n", encoding="utf-8")
            found = dead_code.detect_orphans([orphan], [reader])
            self.assertEqual(found, [display_path(orphan)])

    def test_a_config_a_reader_names_is_clean(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            live = root / "live.json"
            live.write_text("{}", encoding="utf-8")
            reader = root / "server.py"
            reader.write_text("open('live.json')\n", encoding="utf-8")
            self.assertEqual(dead_code.detect_orphans([live], [reader]), [])

    def test_the_orphan_half_warns_without_failing_or_deleting(self):
        with tempfile.TemporaryDirectory() as folder:
            orphan = Path(folder) / "dead.json"
            orphan.write_text("{}", encoding="utf-8")
            with (
                patch.object(dead_code, "data_candidates", return_value=[orphan]),
                patch.object(dead_code, "tracked_files", return_value=[]),
            ):
                self.assertEqual(dead_code.orphan_data(), 0)
            self.assertTrue(orphan.is_file())

    def test_the_orphan_half_is_skipped_when_no_data_file_changed(self):
        """it reads the tracked list, which starts a git process the model-free suite refuses."""
        with (
            patch.object(dead_code, "verdict_cannot_change", return_value=True),
            patch.object(dead_code, "orphan_data") as run,
        ):
            self.assertEqual(dead_code.scoped(["a.py"]), 0)
        run.assert_not_called()

    def test_the_orphan_half_runs_when_a_data_file_changed(self):
        with (
            patch.object(dead_code, "verdict_cannot_change", return_value=True),
            patch.object(dead_code, "orphan_data", return_value=0) as run,
        ):
            self.assertEqual(dead_code.scoped(["a.py"], data_changed=True), 0)
        run.assert_called_once()

    def test_a_folder_a_loader_walks_is_never_a_candidate(self):
        walked = Path(dead_code.project_cfg.CONFIG_DIR) / "comfyui" / "workflows" / "any.json"
        self.assertEqual(dead_code.data_candidates([walked]), [])


if __name__ == "__main__":
    unittest.main()
