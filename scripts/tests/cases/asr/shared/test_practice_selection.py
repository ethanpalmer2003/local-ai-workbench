"""Practice model and language selection contracts without models or GPU access."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.config import launcher_profiles as profile_cfg


class PracticeSelectionTests(unittest.TestCase):
    def test_llm_selection_is_allowlisted_and_shared_gemma_requires_same_weights(self):
        from scripts.launchers.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.asr.shared.practice_selection import Selection
        from scripts.launchers.llamacpp import chat_models

        controls = Selection(
            profile_cfg.AsrStartupEngine.GEMMA_AUDIO, profile_cfg.DEFAULT_TTS, profile_cfg.DEFAULT_MULTILINGUAL_LLM
        )
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls = controls
        self.assertTrue(runtime.shares_gemma())
        other = next(row for row in chat_models.catalog() if row["id"] != controls.llm)
        controls.llm = other["id"]
        self.assertFalse(runtime.shares_gemma())
        catalog = {
            "asr": [{"id": "asr", "available": True}],
            "tts": [{"id": "tts", "available": True}],
            "llm": [{"id": "allowed", "available": True}, {"id": "missing", "available": False}],
        }
        with patch.object(controls, "catalog", return_value=catalog):
            for key in ("C:/arbitrary.gguf", "missing"):
                with self.assertRaises(ValueError):
                    controls.select({"asr": "asr", "tts": "tts", "llm": key})
            self.assertEqual(controls.select({"asr": "asr", "tts": "tts", "llm": "allowed"})["llm"], "allowed")

    def test_workbench_selection_defaults_are_the_plain_defaults(self):
        from scripts.launchers.asr.shared import practice_selection
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection()
        self.assertEqual(controls.engine, profile_cfg.DEFAULT_ASR)
        self.assertEqual(controls.tts, profile_cfg.DEFAULT_TTS)
        self.assertEqual(controls.llm, profile_cfg.DEFAULT_LLM)
        with (
            patch.object(practice_selection.practice_asr, "asr_models", return_value=[]),
            patch.object(practice_selection.practice_models, "tts_models", return_value=[]),
            patch.object(practice_selection.chat_models, "catalog", return_value=[]),
        ):
            catalog = controls.catalog()
        self.assertEqual(
            catalog["defaults"],
            {
                "workbench": {
                    "asr": profile_cfg.DEFAULT_ASR.value,
                    "tts": profile_cfg.DEFAULT_TTS,
                    "llm": profile_cfg.DEFAULT_LLM,
                },
                "practice": {
                    "asr": profile_cfg.DEFAULT_ASR.value,
                    "tts": profile_cfg.DEFAULT_MULTILINGUAL_TTS,
                    "llm": profile_cfg.DEFAULT_MULTILINGUAL_LLM,
                },
            },
        )

    def test_a_saved_llm_the_catalog_no_longer_carries_falls_back_to_the_default(self):
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts", "llamacpp/gemma-4-E4B-it-Q4_0")
        self.assertEqual(controls.llm, profile_cfg.DEFAULT_LLM)
        self.assertIn("llamacpp/gemma-4-E4B-it-Q4_0", controls.error or "")
        self.assertIn(profile_cfg.DEFAULT_LLM, controls.error or "")

    def test_a_saved_tts_the_catalog_no_longer_carries_falls_back_to_the_default(self):
        from scripts.launchers.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "audiocpp/removed-tts")
        self.assertEqual(controls.tts, profile_cfg.DEFAULT_TTS)
        self.assertIn("audiocpp/removed-tts", controls.error or "")

    def test_model_switch_validates_allowlist_and_refuses_active_requests(self):
        from scripts.launchers.asr.shared.practice_selection import Selection

        control = Selection(profile_cfg.AsrStartupEngine.AUDIOCPP, "tts")
        catalog = {"asr": [{"id": "known", "available": True}], "tts": [{"id": "tts", "available": True}]}
        with patch.object(control, "catalog", return_value=catalog):
            with self.assertRaises(ValueError):
                control.select({"asr": "C:/arbitrary.exe", "tts": "tts"})
            with control.request(), control.request(), self.assertRaises(RuntimeError):
                control.select({"asr": "known", "tts": "tts"})
            self.assertEqual(control.select({"asr": "known", "tts": "tts"}), {"asr": "known", "tts": "tts"})
            with self.assertRaises(RuntimeError):
                control.select({"asr": "known", "tts": "tts"})

    def test_language_options_intersect_selected_asr_with_installed_tts(self):
        from scripts.config.models import api as models
        from scripts.launchers.asr.shared import languages

        catalog = {
            "language_names": {"en": "English", "ja": "Japanese", "th": "Thai"},
            "models": [
                {
                    "name": "Selected ASR",
                    "model_ids": ["checkpoint"],
                    "tasks": ["asr"],
                    "languages": ["en", "ja", "th"],
                    "notes": "",
                    "coverage_tiers": {"transcription_ready": ["en-US", "ja-JP"], "adaptation_required": ["th-TH"]},
                }
            ],
        }
        model = SimpleNamespace(label="checkpoint", path=Path("selected.gguf"))
        voices = [{"code": code, "locale": code, "voice": code + "-voice"} for code in ("en", "ja", "th")]
        with (
            patch.object(languages.model_languages, "read_catalog", return_value=catalog),
            patch.object(languages.selector, "model", return_value=Path("selected.gguf")),
            patch.object(models, "MODELS", [model]),
            patch.object(languages.practice_models, "language_profiles", return_value=voices),
            patch.object(languages.practice_models, "active_llm_id", None),
            patch.object(
                languages.practice_models,
                "tts_models",
                return_value=[{"id": "tts", "label": "TTS", "default_language": "en-us"}],
            ),
            patch.object(languages.practice_models, "tts_id", return_value="tts"),
        ):
            result = languages.capabilities(profile_cfg.AsrStartupEngine.AUDIOCPP)
        self.assertEqual({row["code"] for row in result["common"]}, {"en", "ja"})
        self.assertEqual(len(result["asr"]["languages"]), 3)
        self.assertEqual(set(result["multilingual"]), {"asr", "tts", "llm"})

    def test_supported_languages_intersect_the_selected_asr_tts_and_llm(self):
        from scripts.launchers.asr.shared import languages

        with (
            patch.object(languages.practice_models, "active_tts_id", profile_cfg.DEFAULT_MULTILINGUAL_TTS),
            patch.object(languages.practice_models, "active_llm_id", profile_cfg.DEFAULT_MULTILINGUAL_LLM),
        ):
            result = languages.capabilities(profile_cfg.AsrStartupEngine.COHERE)
        self.assertEqual(result["multilingual"]["asr"]["model"], "Cohere Transcribe 2.0")
        self.assertEqual(result["multilingual"]["tts"]["model"], "Supertonic 3")
        self.assertEqual(result["multilingual"]["llm"]["model"], "Gemma 4 E4B")
        self.assertIn("35+", result["multilingual"]["llm"]["notes"])
        self.assertIn("140+", result["multilingual"]["llm"]["notes"])
        self.assertNotIn("audio", str(result["multilingual"]["llm"]).lower())
        self.assertEqual(result["tts"]["default_language"], "fr")
        self.assertEqual(
            {row["code"] for row in result["common"]},
            {"en", "es", "fr", "ja", "de", "ar", "el", "it", "ko", "nl", "pl", "pt", "vi"},
        )
        plain = languages.capabilities(
            profile_cfg.AsrStartupEngine.COHERE, tts_id=profile_cfg.DEFAULT_TTS, llm_id=profile_cfg.DEFAULT_LLM
        )
        self.assertEqual({row["code"] for row in plain["common"]}, {"en", "zh"})

    def test_a_selected_llm_language_list_narrows_the_intersection(self):
        from scripts.launchers.asr.shared import languages

        summary = {"test/llm": {"model": "Test LLM", "languages": ["en", "ja"], "notes": ""}}
        with (
            patch.object(languages.practice_models, "active_tts_id", profile_cfg.DEFAULT_MULTILINGUAL_TTS),
            patch.object(languages.practice_models, "active_llm_id", "test/llm"),
            patch.dict(languages._LLM_LANGUAGE_SUMMARY, summary, clear=True),
        ):
            result = languages.capabilities(profile_cfg.AsrStartupEngine.COHERE)
        self.assertEqual({row["code"] for row in result["common"]}, {"en", "ja"})
        self.assertEqual(result["multilingual"]["llm"]["model"], "Test LLM")


if __name__ == "__main__":
    unittest.main()
