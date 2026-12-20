"""The platform audit detects OS-specific text outside explicit Windows and Linux areas."""

import unittest

from scripts.review.tools import platform_audit
from scripts.shared.platform import audit_markers


class MarkerTests(unittest.TestCase):
    def test_markers_count_platform_branches_and_os_specific_terms(self):
        counts = platform_audit._marker_counts(
            "scripts/launchers/example.py",
            'if project_cfg.IS_WINDOWS:\n    subprocess.run(["taskkill", "/F", "/PID", "1"])\n',
        )
        self.assertEqual(counts["platform-branch"], 1)
        self.assertEqual(counts["windows-specific"], 1)

    def test_linux_markers_and_entry_point_suffixes_are_counted(self):
        counts = platform_audit._marker_counts(
            "bat/linux-example.sh", "#!/bin/sh\n# Linux Ubuntu/Mint uses /opt/rocm and manylinux assets\n"
        )
        self.assertEqual(counts["linux-specific"], 2)
        self.assertEqual(counts["linux-entrypoint"], 1)
        self.assertEqual(counts["linux-path"], 1)

    def test_category_follows_the_owner_role(self):
        self.assertEqual(platform_audit._category("harness/policies/deep_scan.js"), "harness-blockers")
        self.assertEqual(platform_audit._category("scripts/tests/cases/example.md"), "tests")
        self.assertEqual(platform_audit._category("scripts/config/project_config.py"), "config-bindings")
        self.assertEqual(platform_audit._category("notes/linux/SETUP-AND-VALIDATION.md"), "documentation")
        self.assertEqual(platform_audit._category("bat/checks/example.bat"), "os-entrypoints")


class VocabularyTests(unittest.TestCase):
    def test_each_os_vocabulary_is_its_own_variable(self):
        self.assertTrue(audit_markers.WINDOWS_MARKERS.search("taskkill"))
        self.assertFalse(audit_markers.WINDOWS_MARKERS.search("/opt/rocm"))
        self.assertTrue(audit_markers.LINUX_MARKERS.search("/opt/rocm"))
        self.assertFalse(audit_markers.LINUX_MARKERS.search("taskkill"))
        self.assertTrue(audit_markers.BRANCH_MARKERS.search("sys.platform"))
        self.assertFalse(audit_markers.BRANCH_MARKERS.search("/opt/rocm"))

    def test_generic_combination_includes_all_three_vocabularies(self):
        self.assertEqual(
            [name for name, _pattern in audit_markers.MARKERS],
            ["platform-branch", "windows-specific", "linux-specific"],
        )
        self.assertEqual(
            [pattern for _name, pattern in audit_markers.MARKERS],
            [audit_markers.BRANCH_MARKERS, audit_markers.WINDOWS_MARKERS, audit_markers.LINUX_MARKERS],
        )


class FindingTests(unittest.TestCase):
    def test_every_file_with_os_specific_text_outside_os_areas_is_refused(self):
        found = platform_audit.findings({"scripts/tools/new.py": 2})
        self.assertEqual(len(found), 1)
        self.assertIn("scripts/tools/new.py", found[0])
        self.assertIn("2 match(es)", found[0])


if __name__ == "__main__":
    unittest.main()
