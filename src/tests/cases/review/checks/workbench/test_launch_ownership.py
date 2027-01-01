"""Repo-wide launch ownership audit: root runners, shared guards and no per-launcher takeover."""

import unittest

from src.review.checks.workbench import launch_ownership


class LaunchOwnershipTests(unittest.TestCase):
    def test_a_new_direct_launcher_spawn_is_reported(self):
        issues = launch_ownership._file_issues("src/launchers/new_service.py", "subprocess.Popen(cmd)")
        self.assertTrue(any("bypasses the shared launch guard" in issue for issue in issues))

    def test_an_approved_child_spawn_is_allowed(self):
        self.assertEqual(
            launch_ownership._file_issues("src/launchers/workbench/harness/harnesses.py", "subprocess.Popen(command)"),
            [],
        )

    def test_launcher_specific_takeover_is_reported(self):
        issues = launch_ownership._file_issues("src/launchers/new_service.py", "def replace_existing(): pass")
        self.assertTrue(any("belongs in launch_guard" in issue for issue in issues))

    def test_root_runners_keep_the_shared_identity(self):
        good = "src.shared.launch_runner --identity Demo -- module"
        bad = "python -m module"
        self.assertEqual(launch_ownership._file_issues("scripts/windows/_run.bat", good), [])
        self.assertTrue(
            any("must run through" in issue for issue in launch_ownership._file_issues("scripts/windows/_run.bat", bad))
        )

    def test_live_launch_ownership_audit_passes(self):
        self.assertEqual(launch_ownership.launch_ownership_issues(), [])


if __name__ == "__main__":
    unittest.main()
