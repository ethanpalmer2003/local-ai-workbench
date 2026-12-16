"""Windows terminal launch options quote arguments as literal PowerShell strings."""

import unittest

from scripts.shared.platform.windows import launch as windows_launch


class WindowsTerminalLaunchTests(unittest.TestCase):
    def test_terminal_arguments_are_literal_powershell_strings(self):
        command, _options = windows_launch.launch_options(
            ["backend.exe", "a'b $value `text"], "test", "D:/work/repo/log $value.txt", merge=False, bound=False
        )
        self.assertEqual(
            command[-1],
            "$Host.UI.RawUI.WindowTitle = 'test'; Write-Host 'test'; & 'backend.exe' 'a''b $value `text' 2>&1 | Tee-Object "
            "-FilePath 'D:/work/repo/log $value.txt'",
        )


if __name__ == "__main__":
    unittest.main()
