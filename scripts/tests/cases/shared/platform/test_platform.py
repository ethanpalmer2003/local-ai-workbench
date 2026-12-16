"""The platform package selects Windows 11 or Linux Ubuntu/Mint and owns their bindings."""

import unittest
from unittest.mock import patch

from scripts.shared.platform import selection


class TargetSelectionTests(unittest.TestCase):
    def test_only_windows_and_linux_targets_are_accepted(self):
        self.assertEqual(selection.current_target(selection.WINDOWS_PLATFORM), "windows")
        self.assertEqual(selection.current_target(selection.LINUX_PLATFORM), "linux")
        with self.assertRaisesRegex(selection.UnsupportedPlatformError, "Unsupported host platform"):
            selection.current_target("darwin")

    def test_the_current_target_is_one_of_the_supported_targets(self):
        with patch.object(selection, "python_platform", return_value=selection.WINDOWS_PLATFORM):
            self.assertEqual(selection.current_target(), "windows")
        with patch.object(selection, "python_platform", return_value=selection.LINUX_PLATFORM):
            self.assertEqual(selection.current_target(), "linux")
        self.assertIn(selection.TARGET, selection.SUPPORTED_TARGETS)


if __name__ == "__main__":
    unittest.main()
