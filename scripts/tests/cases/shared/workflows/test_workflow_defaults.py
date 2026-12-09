"""The two workflows declare their default speech stack once. Every consumer reads from it."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from scripts.config.models import api as models
from scripts.launchers import launcher_config as cfg
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.llamacpp import chat_models


class WorkflowDefaultsTests(unittest.TestCase):
    def test_chat_profile_owns_the_kobold_and_breeze_defaults(self):
        # - the overlay may replace the model, voice and instruction. The wiring must not change
        self.assertEqual(cfg.KOBOLD_CHAT.framework, "koboldcpp")
        self.assertIsNone(cfg.KOBOLD_CHAT.asr_engine)
        # - the proxy derives its default voice from this stack. A resolved clip reference means cloning
        self.assertEqual(cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, cfg.KOBOLD_CHAT.tts_voice)
        self.assertTrue(cfg.KOBOLD_CHAT.llm_model.startswith("koboldcpp/"))
        self.assertEqual(cfg.KOBOLD_CHAT.tts_model, cfg.AUDIOCPP_SERVICE.model)
        self.assertIn(cfg.KOBOLD_CHAT.tts_model, cfg.BREEZE_MODELS)
        self.assertEqual(cfg.KOBOLDCPP_SERVICE.model, cfg.KOBOLD_CHAT.llm_model)
        # - the character chat never transcribes, so its stack starts with no engine and no Whisper
        self.assertIsNone(cfg.KOBOLDCPP_SERVICE.transcription_engine)
        self.assertEqual(cfg.AUDIOCPP_SERVICE.voice, cfg.KOBOLD_CHAT.tts_voice)
        self.assertEqual(cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, cfg.KOBOLD_CHAT.tts_voice)

    def test_language_practice_profile_owns_the_gemma_supertonic_and_asr_defaults(self):
        self.assertEqual(cfg.LANGUAGE_PRACTICE.framework, "llamacpp")
        # - Practice needs microphone turns and captions, so it streams from AudioCpp. The shared
        #   transcription gateway keeps llama.cpp, whose one-shot request is faster on the same model.
        self.assertEqual(cfg.LANGUAGE_PRACTICE.asr_engine, cfg.AsrStartupEngine.QWEN3_AUDIOCPP)
        self.assertEqual(cfg.ASR_SERVICE.engine, cfg.AsrStartupEngine.QWEN3_ASR)
        self.assertEqual(chat_models.default_id(), cfg.LANGUAGE_PRACTICE.llm_model)
        with patch.object(practice_models, "active_tts_id", None):
            self.assertEqual(practice_models.tts_id(), cfg.LANGUAGE_PRACTICE.tts_model)
        self.assertEqual(cfg.SUPERTONIC_TTS.voice, cfg.LANGUAGE_PRACTICE.tts_voice)
        self.assertEqual(cfg.LANGUAGE_PRACTICE.tts_model, cfg.SUPERTONIC_MODEL)
        self.assertEqual(practice_models.tts_spec()["family"], "supertonic")
        self.assertEqual(cfg.GEMMA_AUDIO_ASR.model, models.path(cfg.LANGUAGE_PRACTICE.llm_model))
        self.assertEqual(models.path(cfg.LANGUAGE_PRACTICE.tts_model).name, "supertonic-3-q8_0.gguf")

    def test_derived_defaults_read_the_profile_rather_than_each_other(self):
        with patch.object(cfg, "LANGUAGE_PRACTICE", replace(cfg.LANGUAGE_PRACTICE, llm_model="elsewhere/chat")):
            self.assertEqual(chat_models.default_id(), "elsewhere/chat")
        with (
            patch.object(cfg, "LANGUAGE_PRACTICE", replace(cfg.LANGUAGE_PRACTICE, tts_model="elsewhere/tts")),
            patch.object(practice_models, "active_tts_id", None),
        ):
            self.assertEqual(practice_models.tts_id(), "elsewhere/tts")


if __name__ == "__main__":
    unittest.main()
