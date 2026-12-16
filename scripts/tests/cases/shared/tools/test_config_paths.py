"""Config path resolution and OS-neutral executable naming contracts."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.asr.file_profiles import _binary
from scripts.shared.platform import api as platform_api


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


class PlatformDerivationTests(unittest.TestCase):
    def test_exe_name_follows_the_suffix(self):
        self.assertEqual(project_cfg.exe_name("llama-server"), f"llama-server{platform_api.EXECUTABLE_SUFFIX}")
        with patch.object(platform_api, "EXECUTABLE_SUFFIX", ""):
            self.assertEqual(project_cfg.exe_name("llama-server"), "llama-server")

    def test_asr_binary_name_follows_the_suffix(self):
        with patch.object(platform_api, "EXECUTABLE_SUFFIX", ".exe"):
            self.assertEqual(_binary("audiocpp", "vulkan/audiocpp_cli.exe").name, "audiocpp_cli.exe")
        with patch.object(platform_api, "EXECUTABLE_SUFFIX", ""):
            self.assertEqual(_binary("audiocpp", "vulkan/audiocpp_cli.exe").name, "audiocpp_cli")


if __name__ == "__main__":
    unittest.main()
