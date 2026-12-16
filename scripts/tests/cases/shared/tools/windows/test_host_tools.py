"""Windows host tool bindings and Visual Studio environment resolution."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.benchmarks.llamacpp.hrx.windows import hrx_tensor_probe as probe
from scripts.config import project_config as project_cfg
from scripts.download.frameworks.llamacpp.windows import rdna_build
from scripts.download.frameworks.windows import native_build
from scripts.review.audit import rocm_inventory
from scripts.shared.platform import api as platform_api
from scripts.shared.platform.windows import paths as windows_paths


class HostToolsTests(unittest.TestCase):
    def test_bindings_are_absolute_and_derived_from_their_roots(self):
        tools = platform_api.windows_tool_paths()
        self.assertTrue(project_cfg.AMD_ROCM_PROGRAM_ROOT.is_absolute())
        self.assertEqual(tools.vswhere_exe.name, "vswhere.exe")
        self.assertEqual(tools.rc_exe, tools.windows_kits_root / "bin" / tools.windows_sdk_version / "x64" / "rc.exe")
        self.assertEqual(tools.msvc_root.name, tools.msvc_version)
        self.assertEqual(rdna_build.BUILD_DEFAULTS.rocm_path, str(project_cfg.ROCM_DIST_DIR))

    def test_the_visual_studio_environment_refuses_off_windows(self):
        with (
            patch.object(native_build.platform_api, "TARGET", "linux"),
            self.assertRaisesRegex(native_build.updater.UpdateError, "Windows-only"),
        ):
            native_build.visual_studio_environment()

    def test_consumers_read_the_bindings_instead_of_their_own_literals(self):
        self.assertIs(rocm_inventory.AMD_ROOT, project_cfg.AMD_ROCM_PROGRAM_ROOT)
        self.assertEqual(rdna_build.BUILD_DEFAULTS.rc_compiler, str(platform_api.windows_tool_paths().rc_exe))
        with (
            TemporaryDirectory() as folder,
            patch.dict(
                os.environ,
                {
                    "MSVC_ROOT": str(Path(folder) / "msvc"),
                    "WINDOWS_KITS_ROOT": str(Path(folder) / "kits"),
                    "WINDOWS_SDK_VERSION": "10.0.1",
                },
            ),
        ):
            compiler, env = probe.native_build_environment()
        self.assertEqual(compiler, Path(folder) / "msvc/bin/Hostx64/x64/cl.exe")
        self.assertIn(str(Path(folder) / "kits/Include/10.0.1/ucrt"), env["INCLUDE"])

    def test_the_vswhere_call_uses_the_configured_executable(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(
                windows_paths, "tool_paths", return_value=SimpleNamespace(vswhere_exe=Path(folder) / "vswhere.exe")
            ),
            patch.object(project_cfg, "component", return_value=SimpleNamespace(generated_dir=Path(folder))),
            patch.object(native_build.subprocess, "check_output") as check,
        ):
            (Path(folder) / "vs/VC/Auxiliary/Build").mkdir(parents=True)
            (Path(folder) / "vs/VC/Auxiliary/Build/vcvarsall.bat").write_text("@echo off\n", encoding="utf-8")
            check.side_effect = [str(Path(folder) / "vs"), "A=1\n"]
            env = native_build.visual_studio_environment()
            self.assertEqual(check.call_args_list[0].args[0][0], str(Path(folder) / "vswhere.exe"))
            self.assertEqual(env, {"A": "1"})
            self.assertTrue((Path(folder) / "build-environment.cmd").is_file())


if __name__ == "__main__":
    unittest.main()
