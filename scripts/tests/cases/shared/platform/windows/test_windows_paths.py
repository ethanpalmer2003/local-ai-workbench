"""Windows path, executable and host-tool bindings."""

import unittest
from pathlib import Path

from scripts.shared.platform import api
from scripts.shared.platform.linux import paths as linux_paths
from scripts.shared.platform.windows import paths as windows_paths


class WindowsPathBindingTests(unittest.TestCase):
    def test_the_facade_exposes_the_selected_bindings(self):
        expected = windows_paths if api.TARGET == "windows" else linux_paths
        self.assertEqual(api.EXECUTABLE_SUFFIX, expected.EXE_SUFFIX)
        self.assertEqual(api.VENV_DIRECTORY_NAME, expected.VENV_BIN_NAME)
        self.assertEqual(api.HSA_LIBRARY_NAME, expected.HSA_RUNTIME_NAME)

    def test_windows_paths_use_windows_layout_and_tool_overrides(self):
        data = Path("sample")
        self.assertEqual(windows_paths.rocm_root(data), data / "windows" / "ROCm" / windows_paths.ROCM_DIST_NAME)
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


if __name__ == "__main__":
    unittest.main()
