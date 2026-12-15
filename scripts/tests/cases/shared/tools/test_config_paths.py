"""Config text resolves the repository root, and a config that is not an object fails where it is named."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts.benchmarks.llamacpp.hrx import hrx_tensor_probe as probe
from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.asr.file_profiles import _binary
from scripts.download.frameworks import native_build
from scripts.download.frameworks.llamacpp import rdna_build
from scripts.review.audit import rocm_inventory
from scripts.tests.shared.model_free import fixture_processes


class ConfigPathTests(unittest.TestCase):
    def test_a_placeholder_resolves_to_the_repository_root(self):
        text = paths._resolve_text('{"path": "{AI_ROOT}/data"}')
        self.assertEqual(text, f'{{"path": "{project_cfg.BASE_DIR.as_posix()}/data"}}')

    def test_a_json_object_loads_with_its_placeholder_resolved(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "server.json"
            path.write_text('{"root": "{AI_ROOT}"}', encoding="utf-8")
            self.assertEqual(paths.load_json(path), {"root": project_cfg.BASE_DIR.as_posix()})

    def test_a_json_array_is_refused_where_the_file_is_named(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "server.json"
            path.write_text("[1, 2]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must hold a JSON object"):
                paths.load_json(path)


class HostToolsTests(unittest.TestCase):
    def test_bindings_are_absolute_and_derived_from_their_roots(self):
        self.assertTrue(project_cfg.AMD_ROCM_PROGRAM_ROOT.is_absolute())
        self.assertEqual(project_cfg.VSWHERE_EXE.name, "vswhere.exe")
        self.assertEqual(
            project_cfg.RC_EXE,
            project_cfg.WINDOWS_KITS_ROOT / "bin" / project_cfg.WINDOWS_SDK_VERSION / "x64" / "rc.exe",
        )
        self.assertEqual(project_cfg.MSVC_ROOT.name, project_cfg.MSVC_VERSION)
        self.assertEqual(rdna_build.BUILD_DEFAULTS.rocm_path, str(project_cfg.ROCM_DIST_DIR))

    def test_the_visual_studio_environment_refuses_off_windows(self):
        with (
            patch.object(project_cfg, "IS_WINDOWS", False),
            self.assertRaisesRegex(native_build.updater.UpdateError, "Windows-only"),
        ):
            native_build.visual_studio_environment()

    def test_consumers_read_the_bindings_instead_of_their_own_literals(self):
        self.assertIs(rocm_inventory.AMD_ROOT, project_cfg.AMD_ROCM_PROGRAM_ROOT)
        self.assertEqual(rdna_build.BUILD_DEFAULTS.rc_compiler, str(project_cfg.RC_EXE))
        with (
            TemporaryDirectory() as folder,
            patch.object(project_cfg, "MSVC_ROOT", Path(folder) / "msvc"),
            patch.object(project_cfg, "WINDOWS_KITS_ROOT", Path(folder) / "kits"),
            patch.object(project_cfg, "WINDOWS_SDK_VERSION", "10.0.1"),
        ):
            compiler, env = probe.native_build_environment()
        self.assertEqual(compiler, Path(folder) / "msvc/bin/Hostx64/x64/cl.exe")
        self.assertIn(str(Path(folder) / "kits/Include/10.0.1/ucrt"), env["INCLUDE"])

    def test_the_vswhere_call_uses_the_configured_executable(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(project_cfg, "VSWHERE_EXE", Path(folder) / "vswhere.exe"),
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


class PlatformDerivationTests(unittest.TestCase):
    def test_exe_name_follows_the_suffix(self):
        self.assertEqual(project_cfg.exe_name("llama-server"), f"llama-server{project_cfg.EXE_SUFFIX}")
        with patch.object(project_cfg, "EXE_SUFFIX", ""):
            self.assertEqual(project_cfg.exe_name("llama-server"), "llama-server")

    def test_asr_binary_name_follows_the_suffix(self):
        with patch.object(project_cfg, "EXE_SUFFIX", ".exe"):
            self.assertEqual(_binary("audiocpp", "vulkan/audiocpp_cli.exe").name, "audiocpp_cli.exe")
        with patch.object(project_cfg, "EXE_SUFFIX", ""):
            self.assertEqual(_binary("audiocpp", "vulkan/audiocpp_cli.exe").name, "audiocpp_cli")

    def _fresh_linux(self, script: str, *, spoof_platform: bool = True) -> subprocess.CompletedProcess[str]:
        """With the platform spoof, sys.platform is set before the first project.

        import, so import-time constants take the Linux derivation on any host.
        Without it the script patches the config values itself, for imports whose
        own dependencies branch on the real platform (psutil inside the catalogs).
        """
        if spoof_platform:
            script = "import sys\nsys.platform = 'linux'\n" + script
        env = {**os.environ, "PYTHONPATH": str(project_cfg.BASE_DIR)}
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=project_cfg.BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed

    @fixture_processes()
    def test_a_fresh_linux_import_derives_linux_paths(self):
        completed = self._fresh_linux(
            "import os\n"
            "os.environ.pop('AMD_ROCM_ROOT', None)\n"
            "from scripts.config import project_config as c\n"
            "from scripts.benchmarks.shared.provenance import ENGINE_BINARIES\n"
            "assert not c.IS_WINDOWS and c.EXE_SUFFIX == ''\n"
            "assert c.ROCM_DIST_DIR.as_posix() == '/opt/rocm'\n"
            "assert c.ROCM_SDK_BIN_DIR.as_posix() == '/opt/rocm/bin'\n"
            "assert c.AMD_ROCM_PROGRAM_ROOT.as_posix() == '/opt/rocm'\n"
            "assert c.LIBHSA_NAME == 'hsa-runtime64.so.1'\n"
            "assert c.VENV_BIN_DIR.name == 'bin' and c.VENV_PYTHON.name == 'python'\n"
            "assert c.exe_name('llama-server') == 'llama-server'\n"
            "assert 'llama-server' in ENGINE_BINARIES\n"
            "assert all(not name.endswith('.exe') for name in ENGINE_BINARIES)\n"
            "print('ok')\n"
        )
        self.assertIn("ok", completed.stdout)

    @fixture_processes()
    def test_a_fresh_linux_import_selects_linux_assets(self):
        """mocked release asset names, checked against each catalog pattern the way.

        the downloader's asset search checks them.
        """
        completed = self._fresh_linux(
            "import re\n"
            "from scripts.config import project_config as c\n"
            "c.IS_WINDOWS = False\n"
            "c.EXE_SUFFIX = ''\n"
            "from scripts.download.frameworks.framework_catalog import TOOLS\n"
            "by_name = {tool.name: tool for tool in TOOLS}\n"
            "def matches(name, asset):\n"
            "    return re.search(by_name[name].asset_pattern, asset) is not None\n"
            "assert matches('llamacpp/vulkan', 'llama-b1-bin-ubuntu-vulkan-x64.tar.gz')\n"
            "assert not matches('llamacpp/vulkan', 'llama-b1-bin-win-vulkan-x64.zip')\n"
            "assert matches('llamacpp/rocm/lemonade', 'llama-b1-ubuntu-rocm-gfx110X-x64.zip')\n"
            "assert matches('llamacpp/additions/sccache', 'sccache-v1-x86_64-unknown-linux-musl.tar.gz')\n"
            "assert matches('loom/serve', 'loom-serve-0.3.0-manylinux_2_39_x86_64.zip')\n"
            "assert matches('loom/sdk', 'hrx_loom-0.3.0-py3-none-manylinux_2_39_x86_64.whl')\n"
            "assert not matches('loom/sdk', 'hrx_loom-0.3.0+asan-py3-none-manylinux_2_39_x86_64.whl')\n"
            "assert matches('koboldcpp', 'koboldcpp-linux-x64-nocuda')\n"
            "assert matches('asr/parakeetcpp/vulkan', 'parakeet-v1-bin-linux-vulkan-x64.tar.gz')\n"
            "assert by_name['asr/parakeetcpp/cpu-stream'].exe == 'libparakeet.so'\n"
            "assert matches('asr/nemo-speechcpp/vulkan', 'nemo-speech-0.3.1-linux-x86_64-vulkan.tar.gz')\n"
            "assert matches('benchmarks/jscpd', 'jscpd-linux-x64-gnu.tar.gz')\n"
            "assert not by_name['audiocpp/vulkan'].in_use\n"
            "assert 'Windows' in by_name['audiocpp/vulkan'].deferred_reason\n"
            "assert not by_name['audiocpp/additions/espeak-ng'].in_use\n"
            "assert matches('asr/speechcpp/vulkan', 'speech-0.9.0-linux-x64-vulkan.zip')\n"
            "comfy = next(tool for tool in TOOLS if tool.exe == 'comfyui-rocm-updater.bat')\n"
            "assert not comfy.in_use\n"
            "print('ok')\n",
            spoof_platform=False,
        )
        self.assertIn("ok", completed.stdout)


if __name__ == "__main__":
    unittest.main()
