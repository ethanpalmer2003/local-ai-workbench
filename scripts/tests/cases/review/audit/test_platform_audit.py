"""The platform audit categorizes OS-specific text and fails uncategorized or grown files."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.review.tools import platform_audit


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
        self.assertEqual(counts["linux-specific"], 5)
        self.assertEqual(counts["linux-entrypoint"], 1)
        self.assertEqual(counts["linux-path"], 1)

    def test_category_follows_the_owner_role(self):
        self.assertEqual(platform_audit._category("harness/policies/deep_scan.js"), "harness-blockers")
        self.assertEqual(platform_audit._category("scripts/tests/cases/example.md"), "tests")
        self.assertEqual(platform_audit._category("scripts/config/project_config.py"), "config-bindings")
        self.assertEqual(platform_audit._category("notes/LINUX-SETUP-AND-VALIDATION.md"), "documentation")
        self.assertEqual(platform_audit._category("bat/checks/example.bat"), "os-entrypoints")


class FindingTests(unittest.TestCase):
    def test_a_new_file_with_os_text_is_uncategorized(self):
        found = platform_audit.findings(
            {"scripts/tools/new.py": 2}, {"scripts/tools/old.py": {"category": "repository-tools", "count": 1}}
        )
        self.assertEqual(found, ["scripts/tools/new.py: uncategorized OS-specific text (2 match(es))"])

    def test_growth_over_the_reviewed_count_is_refused(self):
        baseline = {"scripts/config/project_config.py": {"category": "config-bindings", "count": 4}}
        self.assertEqual(platform_audit.findings({"scripts/config/project_config.py": 4}, baseline), [])
        self.assertEqual(
            platform_audit.findings({"scripts/config/project_config.py": 5}, baseline),
            ["scripts/config/project_config.py: OS-specific markers grew from 4 to 5"],
        )

    def test_the_baseline_requires_known_categories_and_positive_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "platform-boundaries.json"
            path.write_text(
                json.dumps({"files": {"scripts/x.py": {"category": "unknown", "count": 1}}}), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "Unknown category"):
                platform_audit.load_baseline(path)
            path.write_text(
                json.dumps({"files": {"scripts/x.py": {"category": "other", "count": 0}}}), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "Invalid match count"):
                platform_audit.load_baseline(path)


if __name__ == "__main__":
    unittest.main()
