"""Speech engine routing and CPU profile contracts without native model launches."""

import json
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config import project_config as project_cfg
from scripts.config.shared import hardware
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.audiocpp import audiocpp_catalog
from scripts.launchers.koboldcpp import kobold, kobold_lite, speech
from scripts.launchers.runtime import gpu_selection
from scripts.tests.shared.paths import CasePaths


class SpeechProfiles(unittest.TestCase):
    def test_speech_engines_are_the_configured_one_and_the_audiocpp_proxy(self):
        self.assertEqual(
            [engine.value for engine in profile_cfg.KoboldcppSpeechStartupEngine], ["configured", "audiocpp"]
        )

    def test_practice_default_is_supertonic_with_a_preset_voice(self):
        spec = practice_models.tts_spec()
        self.assertEqual(spec["family"], "supertonic")
        self.assertEqual(spec["id"], profile_cfg.SUPERTONIC_MODEL)
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.tts_voice, speech_cfg.SUPERTONIC_TTS.voice)
        self.assertEqual(profile_cfg.tts_class_for(profile_cfg.SUPERTONIC_MODEL).value, "fast-multilingual")

    def test_practice_languages_are_listed_first(self):
        """the model's own order takes over after the targets."""
        rows = practice_models.language_profiles()
        self.assertEqual([row["code"] for row in rows[:5]], list(profile_cfg.PRACTICE_LANGUAGES))
        self.assertEqual(len(rows), 31)
        self.assertEqual(rows[5]["code"], "ko")

    def test_existing_session_is_not_replaced(self):
        with (
            patch.object(
                speech_cfg.KOBOLDCPP_SERVICE, "speech_engine", profile_cfg.KoboldcppSpeechStartupEngine.CONFIGURED
            ),
            patch.object(kobold, "backend_running", return_value=True),
            patch.object(kobold, "start_kobold") as start,
            self.assertRaisesRegex(RuntimeError, "occupied"),
        ):
            kobold.main(["--speech-engine", "audiocpp"])
        start.assert_not_called()

    def test_kobold_loads_no_tts_model_itself(self):
        with patch.object(
            speech_cfg.KOBOLDCPP_SERVICE, "speech_engine", profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP
        ):
            command = kobold.server_command("shared")
        self.assertNotIn("--ttsmodel", command)
        self.assertNotIn("--ttsgpu", command)

    def test_external_config_selects_cpu_without_other_models(self):
        spec = practice_models.tts_spec()
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(project_cfg, "GENERATED_DIR", Path(folder)),
        ):
            command = speech.audio_command(18881)
            config = json.loads(Path(command[command.index("--config") + 1]).read_text())
        self.assertEqual(config["backend"], "cpu")
        self.assertEqual(config["threads"], speech_cfg.AUDIOCPP_SPEECH.threads)
        self.assertEqual([model["id"] for model in config["models"]], [spec["id"]])
        self.assertEqual(config["models"][0]["path"], spec["path"])
        self.assertEqual(command[-2:], ["--model-id", spec["id"]])

    def test_a_vulkan_backend_records_the_resolved_device(self):
        spec = practice_models.tts_spec()
        with (
            CasePaths(__file__).temporary_directory() as folder,
            patch.object(project_cfg, "GENERATED_DIR", Path(folder)),
            patch(
                "scripts.launchers.audiocpp.tts_server.gpu_selection.device_for_binary",
                return_value=gpu_selection.Device("Vulkan0", hardware.discrete_gpu(), 0),
            ),
        ):
            command = speech.audio_command(18881, backend="vulkan")
            config = json.loads(Path(command[command.index("--config") + 1]).read_text())
        self.assertEqual(config["device"], 0)
        self.assertEqual(config["models"][0]["id"], spec["id"])

    def test_speech_provider_routes_to_the_audiocpp_proxy(self):
        def serve(handler, *_args):
            instance = handler.__new__(handler)
            instance.path = "/v1/audio/speech"
            instance.headers = Message()
            instance._forward("POST")

        payload = json.dumps(
            {"input": "Hello", "model": "stale-model", "voice_ref": "stale.wav", "stream": True}
        ).encode()
        with (
            patch.object(
                speech_cfg.KOBOLDCPP_SERVICE, "speech_engine", profile_cfg.KoboldcppSpeechStartupEngine.AUDIOCPP
            ),
            patch.object(kobold_lite, "serve_proxy", side_effect=serve),
            patch.object(kobold_lite, "read_request_body", return_value=payload),
            patch.object(kobold_lite, "relay_stream") as relay,
        ):
            kobold_lite.run_proxy()
            target = relay.call_args.args[2]
            body = json.loads(relay.call_args.args[4])
        self.assertEqual(target, f"http://127.0.0.1:{speech_cfg.AUDIOCPP_SERVICE.internal_port}/v1/audio/speech")
        self.assertEqual(body["model"], profile_cfg.SUPERTONIC_MODEL)
        self.assertNotIn("voice_ref", body)
        self.assertEqual(body["options"]["voice_id"], speech_cfg.SUPERTONIC_TTS.voice)
        self.assertNotIn("voice", body)
        self.assertTrue(body["stream"])

    def test_the_chat_default_is_a_model_the_tracked_catalog_can_resolve(self):
        from scripts.config.models import catalog

        tracked = {model.label for model in catalog.load_catalog(overlay=False)}
        self.assertEqual(speech_cfg.KOBOLDCPP_CHAT_LABELS[0], profile_cfg.DEFAULT_MULTILINGUAL_LLM)
        self.assertIn(profile_cfg.DEFAULT_MULTILINGUAL_LLM, tracked)
        self.assertIn(profile_cfg.KOBOLD_CHAT.llm_model, speech_cfg.KOBOLDCPP_MODELS)

    def test_selection_separates_tested_models_from_selectable_untested_ones(self):
        rows = practice_models.tts_models()
        tested = {row["catalog_id"] for row in rows if row["coverage"] == "tested"}
        untested = {row["catalog_id"] for row in rows if row["coverage"] == "untested"}
        self.assertEqual(tested, set(speech_cfg.LIVE_TESTED_TTS_MODELS))
        self.assertEqual(untested, {profile_cfg.KOKORO_MODEL, speech_cfg.AudiocppModel.FISH_DRAMA3_Q2.value})
        self.assertEqual({row["catalog_id"] for row in rows}, tested | untested)
        self.assertIn(speech_cfg.AudiocppModel.BREEZE_DESIGN.value, {row["id"] for row in rows})

    def test_breeze_voices_and_voice_design_are_separate_rows(self):
        breeze = speech_cfg.AudiocppModel.BREEZE_TTS.value
        design = speech_cfg.AudiocppModel.BREEZE_DESIGN.value
        catalog = [
            {"id": breeze, "installed": True, "clone": True, "reference_seconds_limit": None},
            {"id": design, "installed": True, "clone": False, "reference_seconds_limit": None},
        ]
        with patch.object(audiocpp_catalog, "configured_models", return_value=catalog):
            rows = {row["id"]: row for row in practice_models.tts_models() if row["family"] == "breeze_tts"}
        self.assertEqual(set(rows), {breeze, design})
        self.assertEqual(rows[breeze]["label"], "Breeze TTS 2: voices")
        self.assertEqual(rows[design]["label"], "Breeze TTS 2: voice design")
        self.assertEqual(rows[breeze]["voice_mode"], "clone")
        self.assertEqual(rows[design]["voice_mode"], "none")
        self.assertEqual(practice_models.tts_spec(breeze)["id"], breeze)
        self.assertEqual(practice_models.tts_spec(design)["id"], design)
        with patch.object(practice_models, "active_tts_id", design):
            self.assertEqual({row["code"] for row in practice_models.language_profiles()}, {"en", "zh"})

    def test_live_coverage_names_the_three_arms_that_speak_with_a_model(self):
        from scripts.config.models import api as models
        from scripts.tests.cases.probes.audiocpp import audiocpp_backend_compare

        spoke_with = {
            models.path(speech_cfg.AUDIOCPP_SERVICE.model),
            models.path(profile_cfg.LANGUAGE_PRACTICE.tts_model),
            audiocpp_backend_compare.PROFILES["ming3-audio"].model,
        }
        self.assertEqual(spoke_with, {models.path(label) for label in speech_cfg.LIVE_TESTED_TTS_MODELS})

    def test_invalid_speech_json_is_rejected_before_relay(self):
        with self.assertRaises(ValueError):
            speech.speech_body(b"[]")


if __name__ == "__main__":
    unittest.main()
