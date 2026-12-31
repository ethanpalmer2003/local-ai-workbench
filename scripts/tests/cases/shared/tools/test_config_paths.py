"""Config path resolution and OS-neutral executable naming contracts."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.config import paths
from scripts.config import project_config as project_cfg
from scripts.config.speech.asr.file_profiles import _binary
from scripts.config.speech.both.audiocpp import server as audio_server
from scripts.shared.platform import api as platform_api


class ConfigPathTests(unittest.TestCase):
    def test_a_data_placeholder_resolves_to_the_data_root(self):
        text = paths._resolve_text('{"path": "{AI_ROOT}/data"}')
        self.assertEqual(text, f'{{"path": "{project_cfg.DATA_DIR.as_posix()}"}}')
        self.assertEqual(paths._resolve_text("{AI_ROOT}/runs"), f"{project_cfg.BASE_DIR.as_posix()}/runs")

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

    def test_audio_server_model_defaults_are_read_from_the_config(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(
                json.dumps({"models": [{"id": "model/x", "default_request_options": {"voice": "F1", "seed": 42}}]}),
                encoding="utf-8",
            )
            self.assertEqual(audio_server.request_defaults("model/x", path), {"voice": "F1", "seed": 42})
            self.assertEqual(audio_server.required_text_default("model/x", "voice", path), "F1")
            with self.assertRaisesRegex(ValueError, "no string seed default"):
                audio_server.required_text_default("model/x", "seed", path)


class PlatformDerivationTests(unittest.TestCase):
    def test_exe_name_follows_the_suffix(self):
        self.assertEqual(project_cfg.exe_name("llama-server"), f"llama-server{platform_api.EXECUTABLE_SUFFIX}")
        self.assertEqual(project_cfg.exe_name("llama-server", ""), "llama-server")

    def test_asr_binary_name_follows_the_suffix(self):
        self.assertEqual(_binary("speech/both/audiocpp", "vulkan/audiocpp_cli.exe", ".exe").name, "audiocpp_cli.exe")
        self.assertEqual(_binary("speech/both/audiocpp", "vulkan/audiocpp_cli.exe", "").name, "audiocpp_cli")


if __name__ == "__main__":
    unittest.main()
