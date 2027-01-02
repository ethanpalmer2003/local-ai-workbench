"""Brief release checks use isolated native configs and model-specific controls."""

import contextlib
import io
import json
import unittest

from src.config import launcher_speech as speech_cfg
from src.config import project_config as project_cfg
from src.launchers.speech.both.audiocpp import audiocpp_catalog, tts_proxy
from src.tests.cases.probes.audiocpp import audiocpp_backend_compare as compare
from src.tests.shared.paths import CasePaths


class TtsProfiles(unittest.TestCase):
    def test_stream_log_uses_44100_hz(self):
        stats = {"audio_bytes": 88200, "ttfb": 0.2, "total": 2, "disconnected": 0}
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            tts_proxy._log_stream_stats("test", "1", stats, speech_cfg.AudiocppModel.SUPERTONIC_3.value)
        self.assertIn("dur=1s", output.getvalue())

    def test_an_unreadable_wav_reports_no_duration_instead_of_failing_the_reply(self):
        """the duration is telemetry. A mislabelled body still reaches the client."""
        self.assertEqual(tts_proxy._wav_duration(b"RIFF\x00\x00\x00\x00WAVEgarbage"), 0.0)
        self.assertEqual(tts_proxy._wav_duration(b"not a wave file"), 0.0)

    def test_page_assets_are_explicit_and_preserve_file_opening_support(self):
        for path in (
            "/language-practice",
            "/fullstacktest/",
            "/compare-tts/",
            "/modelsettings/",
            "/speech-views.js",
            "/comparison.js",
            "/speech.css",
            "/practice-models.js",
            "/practice.js",
            "/practice-chat.js",
            "/practice-status.js",
            "/practice-worklet.js",
            "/shared/browser/pcm_audio.js",
            "/shared/browser/image_generation.js",
            "/shared/browser/video_generation.js",
            "/shared/browser/speech_tools.js",
            "/shared/browser/speech_client.js",
            "/shared/browser/workspace_lifecycle.js",
        ):
            self.assertIsNotNone(tts_proxy.test_asset(path))
        self.assertIsNone(tts_proxy.test_asset("/image-comparison.js"))
        self.assertIsNone(tts_proxy.test_asset("/comparison-pickers.js"))
        self.assertIsNone(tts_proxy.test_asset("/practice"))
        self.assertIsNone(tts_proxy.test_asset("/comparison/"))
        self.assertIsNone(tts_proxy.test_asset("/language-practice/"))
        self.assertIsNone(tts_proxy.test_asset("/fullstacktest"))
        self.assertIsNone(tts_proxy.test_asset("/compare-tts"))
        self.assertIsNone(tts_proxy.test_asset("/modelsettings"))
        self.assertIsNone(tts_proxy.test_asset("/fullstacktest/../../../.env"))

    def test_release_executables_use_parallel_short_roots(self):
        self.assertEqual(compare.BUILDS["vulkan"].parent, project_cfg.AUDIOCPP_FRAMEWORK_DIR / "vulkan")
        self.assertEqual(compare.BUILDS["rocm-release"].parent, project_cfg.AUDIOCPP_FRAMEWORK_DIR / "rocm")

    def test_profiles_generate_single_model_configs(self):
        with CasePaths(__file__).temporary_directory() as directory:
            from pathlib import Path

            for name, profile in compare.PROFILES.items():
                for backend in ("vulkan", "hip"):
                    path = Path(directory) / f"{name}-{backend}.json"
                    compare.make_config(backend, path, profile)
                    config = json.loads(path.read_text())
                    self.assertEqual(config["backend"], backend)
                    self.assertEqual(len(config["models"]), 1)
                    model = config["models"][0]
                    self.assertEqual(
                        (model["family"], model["task"], model["mode"]), (profile.family, "tts", "offline")
                    )
                    self.assertEqual(model["path"], str(profile.model))

    def test_a_voice_reference_comes_from_the_directory_named_for_it(self):
        with CasePaths(__file__).temporary_directory() as folder:
            from pathlib import Path

            root = Path(folder)
            clip = root / "library" / "placeholder_name_1" / "generated" / "placeholder_name_1_1.wav"
            clip.parent.mkdir(parents=True)
            clip.write_bytes(b"RIFF")
            clip.with_suffix(".txt").write_text("hello\n", encoding="utf-8")
            lookalike = root / "custom" / "placeholder_name_1_custom" / "generated" / "placeholder_name_1_custom_1.wav"
            lookalike.parent.mkdir(parents=True)
            lookalike.write_bytes(b"RIFF")
            flat = root / "placeholder_name_2" / "placeholder_name_2_1.wav"
            flat.parent.mkdir()
            flat.write_bytes(b"RIFF")
            self.assertEqual(audiocpp_catalog.resolve_voice_ref("placeholder_name_1", root=root), (str(clip), "hello"))
            self.assertEqual(audiocpp_catalog.resolve_voice_ref("placeholder_name_2", root=root), (str(flat), ""))
            self.assertIsNone(audiocpp_catalog.resolve_voice_ref("placeholder_name_1_2", root=root))

    def test_the_30s_cap_build_is_the_reference_a_clone_uses(self):
        """a named variant wins over the preference, so a comparison can pick any built clip."""
        with CasePaths(__file__).temporary_directory() as folder:
            from pathlib import Path

            root = Path(folder)
            generated = root / "library" / "placeholder_name_1" / "generated"
            generated.mkdir(parents=True)
            for variant in ("1", "min30", "max30"):
                clip = generated / f"placeholder_name_1_{variant}.wav"
                clip.write_bytes(b"RIFF")
                clip.with_suffix(".txt").write_text(f"text {variant}\n", encoding="utf-8")
            self.assertEqual(
                audiocpp_catalog.resolve_voice_ref("placeholder_name_1", root=root),
                (str(generated / "placeholder_name_1_max30.wav"), "text max30"),
            )
            self.assertEqual(
                audiocpp_catalog.resolve_voice_ref("placeholder_name_1", "min30", root=root),
                (str(generated / "placeholder_name_1_min30.wav"), "text min30"),
            )
            self.assertIsNone(audiocpp_catalog.resolve_voice_ref("placeholder_name_1", "max60", root=root))
            self.assertEqual(
                audiocpp_catalog._voice_variant_names("placeholder_name_1", root=root), ["1", "max30", "min30"]
            )


if __name__ == "__main__":
    unittest.main()
