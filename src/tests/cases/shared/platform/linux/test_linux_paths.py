"""Linux path and executable bindings."""

import unittest
from pathlib import Path

from src.shared.platform.linux import paths as linux_paths


class LinuxPathBindingTests(unittest.TestCase):
    def test_linux_paths_prefer_the_ubuntu_rocm_prefix(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            root = data / "ROCm" / "ubuntu" / "prefix" / "usr"
            (root / ".info").mkdir(parents=True)
            (root / ".info" / "version").write_text("7.1.1\n", encoding="utf-8")
            self.assertEqual(linux_paths.rocm_root(data, {}), root)

    def test_linux_paths_can_select_the_therock_channel(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            ubuntu = data / "ROCm" / "ubuntu" / "prefix" / "usr"
            (ubuntu / ".info").mkdir(parents=True)
            (ubuntu / ".info" / "version").write_text("7.1.1\n", encoding="utf-8")
            therock = data / "ROCm" / "therock-dist-linux-gfx110X-all-10.2.0"
            therock.mkdir(parents=True)
            self.assertEqual(linux_paths.rocm_root(data, {}), ubuntu)
            self.assertEqual(linux_paths.rocm_root(data, {"AI_ROCM_SOURCE": "therock"}), therock)

    def test_linux_paths_use_system_rocm_and_vulkan_overrides(self):
        data = Path("sample")
        self.assertEqual(linux_paths.rocm_root(data, {}), Path("/opt/rocm"))
        self.assertEqual(linux_paths.rocm_root(data, {"AMD_ROCM_ROOT": "/srv/rocm"}), Path("/srv/rocm"))
        self.assertEqual(linux_paths.vulkan_sdk_dir(data, {}), Path("/usr"))
        self.assertEqual(linux_paths.vulkan_sdk_dir(data, {"VULKAN_SDK": "/opt/vulkan"}), Path("/opt/vulkan"))
        self.assertEqual((linux_paths.EXE_SUFFIX, linux_paths.VENV_BIN_NAME), ("", "bin"))


if __name__ == "__main__":
    unittest.main()
