"""The two workflows declare their default speech stack once. Every consumer reads from it."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from scripts.config import launcher_base as base_cfg
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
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
        self.assertEqual(profile_cfg.KOBOLD_CHAT.framework, "koboldcpp")
        self.assertIsNone(profile_cfg.KOBOLD_CHAT.asr_engine)
        self.assertEqual(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, profile_cfg.KOBOLD_CHAT.tts_voice)
        self.assertTrue(profile_cfg.KOBOLD_CHAT.llm_model.startswith("koboldcpp/"))
        self.assertEqual(profile_cfg.KOBOLD_CHAT.tts_model, speech_cfg.AUDIOCPP_SERVICE.model)
        self.assertIn(profile_cfg.KOBOLD_CHAT.tts_model, speech_cfg.BREEZE_MODELS)
        self.assertEqual(speech_cfg.KOBOLDCPP_SERVICE.model, profile_cfg.KOBOLD_CHAT.llm_model)
        self.assertIsNone(speech_cfg.KOBOLDCPP_SERVICE.transcription_engine)
        self.assertEqual(speech_cfg.AUDIOCPP_SERVICE.voice, profile_cfg.KOBOLD_CHAT.tts_voice)
        self.assertEqual(speech_cfg.DEFAULT_AUDIOCPP_PROXY_VOICE.value, profile_cfg.KOBOLD_CHAT.tts_voice)

    def test_language_practice_profile_owns_the_gemma_supertonic_and_asr_defaults(self):
        """Practice needs microphone turns and captions, so its default engine streams."""
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.framework, "llamacpp")
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.asr_engine, profile_cfg.AsrStartupEngine.COHERE)
        self.assertEqual(speech_cfg.ASR_SERVICE.engine, profile_cfg.AsrStartupEngine.COHERE)
        self.assertEqual(chat_models._default_id(), profile_cfg.LANGUAGE_PRACTICE.llm_model)
        with patch.object(practice_models, "active_tts_id", None):
            self.assertEqual(practice_models.tts_id(), profile_cfg.LANGUAGE_PRACTICE.tts_model)
        self.assertEqual(speech_cfg.SUPERTONIC_TTS.voice, profile_cfg.LANGUAGE_PRACTICE.tts_voice)
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.tts_model, profile_cfg.SUPERTONIC_MODEL)
        self.assertEqual(practice_models.tts_spec()["family"], "supertonic")
        self.assertEqual(speech_cfg.GEMMA_AUDIO_ASR.model, models.path(profile_cfg.LANGUAGE_PRACTICE.llm_model))
        self.assertEqual(models.path(profile_cfg.LANGUAGE_PRACTICE.tts_model).name, "supertonic-3-q8_0.gguf")

    def test_coding_default_uses_the_qwen4_strata_profile(self):
        """The tracked default is UD-IQ4_XS. Swift stays a selectable trial."""
        self.assertEqual(coding_clients.DEFAULT_CODING_AGENT_MODEL, "qwen4-35b-a3b-ud-iq4_xs")
        self.assertEqual(coding_clients.STRATA_SERVICE.model, "qwen4-35b-a3b-ud-iq4_xs")

    def test_named_defaults_match_the_stacks_and_services_that_use_them(self):
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.llm_model, profile_cfg.DEFAULT_MULTILINGUAL_LLM)
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.tts_model, profile_cfg.DEFAULT_MULTILINGUAL_TTS)
        self.assertEqual(profile_cfg.LANGUAGE_PRACTICE.asr_engine, profile_cfg.DEFAULT_ASR)
        self.assertEqual(profile_cfg.KOBOLD_CHAT.llm_model, profile_cfg.DEFAULT_LLM)
        self.assertEqual(profile_cfg.KOBOLD_CHAT.tts_model, profile_cfg.DEFAULT_TTS)
        self.assertEqual(speech_cfg.ASR_SERVICE.engine, profile_cfg.DEFAULT_ASR)
        self.assertIn(base_cfg.SDCPP_SERVICE.model, base_cfg.SDCPP_MODELS)
        self.assertEqual(coding_clients.STRATA_SERVICE.model_name, coding_clients.DEFAULT_CODING_AGENT_MODEL)
        self.assertTrue(profile_cfg.default_video_model().startswith("ltx-2.5"))

    def test_derived_defaults_read_the_profile_rather_than_each_other(self):
        with patch.object(
            profile_cfg, "LANGUAGE_PRACTICE", replace(profile_cfg.LANGUAGE_PRACTICE, llm_model="elsewhere/chat")
        ):
            self.assertEqual(chat_models._default_id(), "elsewhere/chat")
        with (
            patch.object(
                profile_cfg, "LANGUAGE_PRACTICE", replace(profile_cfg.LANGUAGE_PRACTICE, tts_model="elsewhere/tts")
            ),
            patch.object(practice_models, "active_tts_id", None),
        ):
            self.assertEqual(practice_models.tts_id(), "elsewhere/tts")


if __name__ == "__main__":
    unittest.main()
