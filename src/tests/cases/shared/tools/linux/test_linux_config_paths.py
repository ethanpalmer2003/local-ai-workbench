"""Fresh Linux imports derive Linux executable, ROCm and catalog selections."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.config import project_config as project_cfg
from src.tests.shared.model_free import fixture_processes


class LinuxDerivationTests(unittest.TestCase):
    def _fresh_linux(self, script: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as folder:
            env = {
                **os.environ,
                "PYTHONPATH": str(project_cfg.BASE_DIR),
                "AI_PLATFORM_DATA_DIR": str(Path(folder) / "platform"),
            }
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
            "import os, sys\n"
            "os.environ.pop('AMD_ROCM_ROOT', None)\n"
            "real = sys.platform\n"
            "sys.platform = 'linux'\n"
            "from src.shared.platform import api as platform_api\n"
            "from src.config import project_config as c\n"
            "sys.platform = real\n"
            "from src.benchmarks.shared.provenance import ENGINE_BINARIES\n"
            "assert platform_api.TARGET == 'linux' and platform_api.EXECUTABLE_SUFFIX == ''\n"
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
        completed = self._fresh_linux(
            "import re, sys\n"
            "real = sys.platform\n"
            "sys.platform = 'linux'\n"
            "from src.shared.platform import api as platform_api\n"
            "sys.platform = real\n"
            "assert platform_api.TARGET == 'linux'\n"
            "from src.download.frameworks.framework_catalog import TOOLS\n"
            "by_name = {tool.name: tool for tool in TOOLS}\n"
            "def matches(name, asset):\n"
            "    return re.search(by_name[name].asset_pattern, asset) is not None\n"
            "assert matches('llamacpp/vulkan', 'llama-b1-bin-ubuntu-vulkan-x64.tar.gz')\n"
            "assert matches('llamacpp/vulkan-stable', 'llama-b1-bin-ubuntu-vulkan-x64.tar.gz')\n"
            "assert not matches('llamacpp/vulkan', 'llama-b1-bin-win-vulkan-x64.zip')\n"
            "assert matches('llamacpp/rocm-lemonade', 'llama-b1-ubuntu-rocm-gfx110X-x64.zip')\n"
            "assert matches('llamacpp/additions/sccache', 'sccache-v1-x86_64-unknown-linux-musl.tar.gz')\n"
            "assert matches('loom/serve', 'loom-serve-0.3.0-manylinux_2_39_x86_64.zip')\n"
            "assert matches('loom/sdk', 'hrx_loom-0.3.0-py3-none-manylinux_2_39_x86_64.whl')\n"
            "assert not matches('loom/sdk', 'hrx_loom-0.3.0+asan-py3-none-manylinux_2_39_x86_64.whl')\n"
            "assert matches('koboldcpp', 'koboldcpp-linux-x64-nocuda')\n"
            "assert matches('speech/asr/parakeetcpp/vulkan', 'parakeet-v1-bin-linux-vulkan-x64.tar.gz')\n"
            "assert by_name['speech/asr/parakeetcpp/cpu-stream'].exe == 'libparakeet.so'\n"
            "assert matches('speech/asr/nemo-speechcpp/vulkan', 'nemo-speech-0.3.1-linux-x86_64-vulkan.tar.gz')\n"
            "assert matches('benchmarks/jscpd', 'jscpd-linux-x64-gnu.tar.gz')\n"
            "assert by_name['speech/both/audiocpp/vulkan'].in_use\n"
            "assert by_name['speech/both/audiocpp/vulkan'].deferred_reason is None\n"
            "assert matches(\n"
            "    'speech/both/audiocpp/vulkan', 'audio-v1-bin-ubuntu-x64-vulkan.tar.gz'\n"
            ")\n"
            "assert matches(\n"
            "    'speech/both/audiocpp/rocm',\n"
            "    'audio-v1-bin-ubuntu-x64-rocm10.0.0-rocblas-test.tar.gz',\n"
            ")\n"
            "assert not matches('speech/both/audiocpp/vulkan', 'audio-v1-bin-windows-x64-vulkan.zip')\n"
            "assert not by_name['speech/both/audiocpp/additions/espeak-ng'].in_use\n"
            "assert not by_name['speech/both/audiocpp/additions/mecab'].in_use\n"
            "assert matches('speech/asr/speechcpp/vulkan', 'speech-0.9.0-linux-x64-vulkan.zip')\n"
            "comfy = next(tool for tool in TOOLS if tool.exe == 'comfyui-rocm-updater.bat')\n"
            "assert not comfy.in_use\n"
            "print('ok')\n"
        )
        self.assertIn("ok", completed.stdout)


if __name__ == "__main__":
    unittest.main()
