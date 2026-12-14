"""The two workflows declare their default speech stack once. Every consumer reads from it."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from scripts.config import launcher_config as cfg
from scripts.config.coding_agent import clients as coding_clients
from scripts.config.models import api as models
from scripts.launchers.asr.shared import practice_models
from scripts.launchers.llamacpp import chat_models


class WorkflowDefaultsTests(unittest.TestCase):
    def test_chat_profile_owns_the_kobold_and_breeze_defaults(self):
        """the overlay may replace the model, voice and instruction. The wiring must not change.

        the proxy derives its default voice from this stack. A resolved clip reference means cloning

        the chat never transcribes, so its stack starts with no engine and no Whisper
        """
        self.assertEqual(cfg.KOBOLD_CHAT.framework, "koboldcpp")
        self.assertIsNone(cfg.KOBOLD_CHAT.asr_engine)
        self.assertEqual(cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, cfg.KOBOLD_CHAT.tts_voice)
        self.assertTrue(cfg.KOBOLD_CHAT.llm_model.startswith("koboldcpp/"))
        self.assertEqual(cfg.KOBOLD_CHAT.tts_model, cfg.AUDIOCPP_SERVICE.model)
        self.assertIn(cfg.KOBOLD_CHAT.tts_model, cfg.BREEZE_MODELS)
        self.assertEqual(cfg.KOBOLDCPP_SERVICE.model, cfg.KOBOLD_CHAT.llm_model)
        self.assertIsNone(cfg.KOBOLDCPP_SERVICE.transcription_engine)
        self.assertEqual(cfg.AUDIOCPP_SERVICE.voice, cfg.KOBOLD_CHAT.tts_voice)
        self.assertEqual(cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, cfg.KOBOLD_CHAT.tts_voice)

    def test_language_practice_profile_owns_the_gemma_supertonic_and_asr_defaults(self):
        """Practice needs microphone turns and captions, so its default engine streams."""
        self.assertEqual(cfg.LANGUAGE_PRACTICE.framework, "llamacpp")
        self.assertEqual(cfg.LANGUAGE_PRACTICE.asr_engine, cfg.AsrStartupEngine.COHERE)
        self.assertEqual(cfg.ASR_SERVICE.engine, cfg.AsrStartupEngine.COHERE)
        self.assertEqual(chat_models.default_id(), cfg.LANGUAGE_PRACTICE.llm_model)
        with patch.object(practice_models, "active_tts_id", None):
            self.assertEqual(practice_models.tts_id(), cfg.LANGUAGE_PRACTICE.tts_model)
        self.assertEqual(cfg.SUPERTONIC_TTS.voice, cfg.LANGUAGE_PRACTICE.tts_voice)
        self.assertEqual(cfg.LANGUAGE_PRACTICE.tts_model, cfg.SUPERTONIC_MODEL)
        self.assertEqual(practice_models.tts_spec()["family"], "supertonic")
        self.assertEqual(cfg.GEMMA_AUDIO_ASR.model, models.path(cfg.LANGUAGE_PRACTICE.llm_model))
        self.assertEqual(models.path(cfg.LANGUAGE_PRACTICE.tts_model).name, "supertonic-3-q8_0.gguf")

    def test_named_defaults_match_the_stacks_and_services_that_use_them(self):
        self.assertEqual(cfg.LANGUAGE_PRACTICE.llm_model, cfg.DEFAULT_MULTILINGUAL_LLM)
        self.assertEqual(cfg.LANGUAGE_PRACTICE.tts_model, cfg.DEFAULT_MULTILINGUAL_TTS)
        self.assertEqual(cfg.LANGUAGE_PRACTICE.asr_engine, cfg.DEFAULT_MULTILINGUAL_ASR)
        self.assertEqual(cfg.KOBOLD_CHAT.llm_model, cfg.DEFAULT_LLM)
        self.assertEqual(cfg.KOBOLD_CHAT.tts_model, cfg.DEFAULT_TTS)
        self.assertEqual(cfg.DEFAULT_CHAT_MODEL, cfg.DEFAULT_MULTILINGUAL_LLM)
        self.assertEqual(cfg.ASR_SERVICE.engine, cfg.DEFAULT_ASR)
        self.assertEqual(cfg.DEFAULT_ASR, cfg.DEFAULT_MULTILINGUAL_ASR)
        self.assertEqual(cfg.SDCPP_SERVICE.model, cfg.DEFAULT_IMAGEGEN)
        self.assertEqual(coding_clients.STRATA_SERVICE.model_name, coding_clients.DEFAULT_CODING_AGENT_MODEL)
        self.assertTrue(cfg.default_video_model().startswith("ltx-2.5"))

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
