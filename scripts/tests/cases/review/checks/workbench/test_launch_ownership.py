"""Repo-wide launch ownership audit: root runners, shared guards and no per-launcher takeover."""

import unittest

from scripts.review.checks.workbench import launch_ownership


class LaunchOwnershipTests(unittest.TestCase):
    def test_a_new_direct_launcher_spawn_is_reported(self):
        issues = launch_ownership._file_issues("scripts/launchers/new_service.py", "subprocess.Popen(cmd)")
        self.assertTrue(any("bypasses the shared launch guard" in issue for issue in issues))

    def test_an_approved_child_spawn_is_allowed(self):
        self.assertEqual(
            launch_ownership._file_issues("scripts/launchers/workbench/harnesses.py", "subprocess.Popen(command)"), []
        )

    def test_launcher_specific_takeover_is_reported(self):
        issues = launch_ownership._file_issues("scripts/launchers/new_service.py", "def replace_existing(): pass")
        self.assertTrue(any("belongs in launch_guard" in issue for issue in issues))

    def test_root_runners_keep_the_shared_identity(self):
        good = "scripts.shared.launch_runner --identity Demo -- module"
        bad = "python -m module"
        self.assertEqual(launch_ownership._file_issues("bat/windows/_run.bat", good), [])
        self.assertTrue(
            any("must run through" in issue for issue in launch_ownership._file_issues("bat/windows/_run.bat", bad))
        )

    def test_live_launch_ownership_audit_passes(self):
        self.assertEqual(launch_ownership.launch_ownership_issues(), [])


if __name__ == "__main__":
    unittest.main()
