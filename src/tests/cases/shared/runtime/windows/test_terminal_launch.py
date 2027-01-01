"""Windows terminal launch options quote arguments as literal PowerShell strings."""

import unittest

from src.shared.platform.windows import launch as windows_launch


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

    def test_visible_console_options_open_a_new_console(self):
        if not hasattr(windows_launch.subprocess, "CREATE_NEW_CONSOLE"):
            self.skipTest("Windows console flags only apply on Windows")
        self.assertEqual(
            windows_launch.visible_console_options(), {"creationflags": windows_launch.subprocess.CREATE_NEW_CONSOLE}
        )


if __name__ == "__main__":
    unittest.main()
