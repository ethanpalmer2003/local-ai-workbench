"""Check and audit rules are candidates when they name one concrete path or module."""

import contextlib
import io
import unittest

from scripts.review.audit import generalization_audit as audit


class GeneralizationAuditTests(unittest.TestCase):
    def test_a_branch_naming_one_concrete_file_is_reported(self):
        source = (
            "def check(relative):\n"
            '    if relative == "scripts/config/comfyui/extra.json":\n'
            "        return 1\n"
            "    return 0\n"
        )
        found = audit._findings_for("check.py", source)
        self.assertEqual(
            [(item.line, item.kind, item.detail) for item in found],
            [(2, "branch", "scripts/config/comfyui/extra.json")],
        )

    def test_a_general_root_prefix_is_not_reported(self):
        source = 'def check(relative):\n    if relative.startswith("scripts/tests/"):\n        return 1\n    return 0\n'
        self.assertEqual(audit._findings_for("check.py", source), [])

    def test_a_module_case_list_with_concrete_paths_is_reported(self):
        source = 'TARGETS = frozenset({"scripts/config/one.py", "scripts/config/two.py"})\n'
        found = audit._findings_for("check.py", source)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].kind, "case list (2)")
        self.assertIn("TARGETS", found[0].detail)

    def test_a_general_root_collection_is_not_reported(self):
        source = 'ROOTS = ("scripts/config/", "scripts/launchers/")\n'
        self.assertEqual(audit._findings_for("check.py", source), [])

    def test_the_live_report_runs_without_failing(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(audit.main([]), 0)
        self.assertIn("Generalization audit", output.getvalue())


if __name__ == "__main__":
    unittest.main()
