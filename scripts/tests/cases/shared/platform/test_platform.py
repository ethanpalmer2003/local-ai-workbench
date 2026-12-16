"""The platform package selects Windows 11 or Linux Ubuntu/Mint and owns their bindings."""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.shared.platform import api, selection
from scripts.shared.platform.linux import paths as linux_paths
from scripts.shared.platform.windows import paths as windows_paths


class TargetSelectionTests(unittest.TestCase):
    def test_only_windows_and_linux_targets_are_accepted(self):
        self.assertEqual(selection.current_target("win32"), "windows")
        self.assertEqual(selection.current_target("linux"), "linux")
        with self.assertRaisesRegex(selection.UnsupportedPlatformError, "Unsupported host platform"):
            selection.current_target("darwin")

    def test_the_current_target_is_one_of_the_supported_targets(self):
        with patch.object(selection, "python_platform", return_value="win32"):
            self.assertEqual(selection.current_target(), "windows")
        with patch.object(selection, "python_platform", return_value="linux"):
            self.assertEqual(selection.current_target(), "linux")
        self.assertIn(selection.TARGET, selection.SUPPORTED_TARGETS)

    def test_the_facade_exposes_the_selected_bindings(self):
        self.assertEqual(api.IS_WINDOWS, selection.IS_WINDOWS)
        self.assertEqual(api.EXE_SUFFIX, ".exe" if selection.IS_WINDOWS else "")
        self.assertEqual(api.VENV_BIN_NAME, "Scripts" if selection.IS_WINDOWS else "bin")


class PathBindingTests(unittest.TestCase):
    def test_windows_paths_use_windows_layout_and_tool_overrides(self):
        data = Path("sample") / "windows"
        self.assertEqual(windows_paths.rocm_root(data), data / "ROCm" / windows_paths.ROCM_DIST_NAME)
        self.assertEqual(windows_paths.rocm_program_root({}), Path(windows_paths.ROCM_PROGRAM_ROOT))
        self.assertEqual(windows_paths.rocm_program_root({"AMD_ROCM_ROOT": "D:/rocm"}), Path("D:/rocm"))
        tools = windows_paths.tool_paths(
            {
                "VSWHERE_PATH": "D:/vs/vswhere.exe",
                "WINDOWS_KITS_ROOT": "D:/kits",
                "WINDOWS_SDK_VERSION": "10.0.1",
                "VS_BUILDTOOLS_ROOT": "D:/vs",
                "MSVC_VERSION": "14.0",
            }
        )
        self.assertEqual(tools.vswhere_exe, Path("D:/vs/vswhere.exe"))
        self.assertEqual(tools.windows_kits_root, Path("D:/kits"))
        self.assertEqual(tools.windows_sdk_version, "10.0.1")
        self.assertEqual(tools.msvc_root, Path("D:/vs/VC/Tools/MSVC/14.0"))
        self.assertEqual(tools.rc_exe, Path("D:/kits/bin/10.0.1/x64/rc.exe"))

    def test_linux_paths_use_system_rocm_and_vulkan_overrides(self):
        data = Path("sample") / "windows"
        self.assertEqual(linux_paths.rocm_root(data, {}), Path("/opt/rocm"))
        self.assertEqual(linux_paths.rocm_root(data, {"AMD_ROCM_ROOT": "/srv/rocm"}), Path("/srv/rocm"))
        self.assertEqual(linux_paths.vulkan_sdk_dir(data, {}), Path("/usr"))
        self.assertEqual(linux_paths.vulkan_sdk_dir(data, {"VULKAN_SDK": "/opt/vulkan"}), Path("/opt/vulkan"))
        self.assertEqual((linux_paths.EXE_SUFFIX, linux_paths.VENV_BIN_NAME), ("", "bin"))


if __name__ == "__main__":
    unittest.main()
