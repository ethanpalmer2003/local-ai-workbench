"""Practice model and language selection contracts without models or GPU access."""

import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.config import launcher_profiles as profile_cfg


class PracticeSelectionTests(unittest.TestCase):
    def test_llm_selection_is_allowlisted_and_shared_gemma_requires_same_weights(self):
        from scripts.launchers.llamacpp import chat_models
        from scripts.launchers.speech.asr.shared.practice_runtime import PracticeRuntime
        from scripts.launchers.speech.asr.shared.practice_selection import CatalogProviders, Selection

        catalog = {
            "asr": [{"id": "asr", "available": True}],
            "tts": [{"id": "tts", "available": True}, {"id": profile_cfg.DEFAULT_TTS, "available": True}],
            "llm": [
                {"id": "allowed", "available": True},
                {"id": "missing", "available": False},
                {"id": profile_cfg.DEFAULT_MULTILINGUAL_LLM, "available": True},
            ],
        }
        providers = CatalogProviders(asr=lambda: catalog["asr"], tts=lambda: catalog["tts"], llm=lambda: catalog["llm"])
        controls = Selection(
            profile_cfg.AsrStartupEngine.GEMMA_AUDIO,
            profile_cfg.DEFAULT_TTS,
            profile_cfg.DEFAULT_MULTILINGUAL_LLM,
            providers=providers,
        )
        runtime = PracticeRuntime.__new__(PracticeRuntime)
        runtime.controls = controls
        self.assertTrue(runtime.shares_gemma())
        other = next(row for row in chat_models.catalog() if row["id"] != controls.llm)
        controls.llm = other["id"]
        self.assertFalse(runtime.shares_gemma())
        for key in ("C:/arbitrary.gguf", "missing"):
            with self.assertRaises(ValueError):
                controls.select({"asr": "asr", "tts": "tts", "llm": key})
        self.assertEqual(controls.select({"asr": "asr", "tts": "tts", "llm": "allowed"})["llm"], "allowed")

    def test_workbench_selection_defaults_are_the_plain_defaults(self):
        from scripts.launchers.speech.asr.shared.practice_selection import CatalogProviders, Selection

        providers = CatalogProviders(asr=lambda: [], tts=lambda: [], llm=lambda: [])
        controls = Selection(providers=providers)
        self.assertEqual(controls.engine, profile_cfg.DEFAULT_ASR)
        self.assertEqual(controls.tts, profile_cfg.DEFAULT_TTS)
        self.assertEqual(controls.llm, profile_cfg.DEFAULT_LLM)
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

    def test_image_and_video_choices_are_selectable_and_allowlisted(self):
        from scripts.launchers.speech.asr.shared.practice_selection import CatalogProviders, Selection

        asr = {"id": profile_cfg.DEFAULT_ASR.value, "available": True}
        tts = {"id": profile_cfg.DEFAULT_TTS, "available": True}
        llm = {"id": profile_cfg.DEFAULT_LLM, "available": True}
        providers = CatalogProviders(asr=lambda: [asr], tts=lambda: [tts], llm=lambda: [llm])
        controls = Selection(providers=providers)
        catalog = controls.catalog()
        self.assertIn("comfyui-qwen21", {row["id"] for row in catalog["image"]})
        self.assertIn("comfyui-flux3", {row["id"] for row in catalog["image"]})
        self.assertIn("comfyui-minimax-h3", {row["id"] for row in catalog["videogen"]})
        self.assertEqual(
            controls.select(
                {
                    "asr": controls.engine.value,
                    "tts": controls.tts,
                    "llm": controls.llm,
                    "image": "comfyui-qwen21",
                    "videogen": "comfyui-minimax-h3",
                }
            )["image"],
            "comfyui-qwen21",
        )
        controls.pending = None
        with self.assertRaises(ValueError):
            controls.select({"asr": controls.engine.value, "tts": controls.tts, "image": "missing"})

    def test_a_saved_llm_the_catalog_no_longer_carries_falls_back_to_the_default(self):
        from scripts.launchers.speech.asr.shared.practice_selection import Selection

        controls = Selection(
            profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "tts", "llm/multilingual_models/gemma-4-E4B-it-Q4_0"
        )
        self.assertEqual(controls.llm, profile_cfg.DEFAULT_LLM)
        self.assertIn("llm/multilingual_models/gemma-4-E4B-it-Q4_0", controls.error or "")
        self.assertIn(profile_cfg.DEFAULT_LLM, controls.error or "")

    def test_a_saved_tts_the_catalog_no_longer_carries_falls_back_to_the_default(self):
        from scripts.launchers.speech.asr.shared.practice_selection import Selection

        controls = Selection(profile_cfg.AsrStartupEngine.GEMMA_AUDIO, "speech/both/audiocpp/removed-tts")
        self.assertEqual(controls.tts, profile_cfg.DEFAULT_TTS)
        self.assertIn("speech/both/audiocpp/removed-tts", controls.error or "")

    def test_model_switch_validates_allowlist_and_refuses_active_requests(self):
        from scripts.launchers.speech.asr.shared.practice_selection import CatalogProviders, Selection

        catalog = {"asr": [{"id": "known", "available": True}], "tts": [{"id": "tts", "available": True}]}
        providers = CatalogProviders(asr=lambda: catalog["asr"], tts=lambda: catalog["tts"], llm=lambda: [])
        control = Selection(profile_cfg.AsrStartupEngine.AUDIOCPP, "tts", providers=providers)
        with self.assertRaises(ValueError):
            control.select({"asr": "C:/arbitrary.exe", "tts": "tts"})
        with control.request(), control.request(), self.assertRaises(RuntimeError):
            control.select({"asr": "known", "tts": "tts"})
        self.assertEqual(control.select({"asr": "known", "tts": "tts"}), {"asr": "known", "tts": "tts"})
        with self.assertRaises(RuntimeError):
            control.select({"asr": "known", "tts": "tts"})

    def test_language_options_intersect_selected_asr_with_installed_tts(self):
        from scripts.launchers.speech.asr.shared import languages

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
        sources = languages.CapabilitySources(
            catalog=catalog,
            model_path=Path("selected.gguf"),
            registry=[model],
            profiles=voices,
            tts_rows=[{"id": "tts", "label": "TTS", "default_language": "en-us"}],
        )
        result = languages.capabilities(
            profile_cfg.AsrStartupEngine.AUDIOCPP,
            tts_id="tts",
            llm_id=profile_cfg.DEFAULT_MULTILINGUAL_LLM,
            sources=sources,
        )
        self.assertEqual({row["code"] for row in result["common"]}, {"en", "ja", "th"})
        self.assertEqual(len(result["asr"]["languages"]), 3)
        self.assertEqual(set(result["multilingual"]), {"asr", "tts", "llm"})

    def test_supported_languages_unite_the_multilingual_asr_and_tts(self):
        from scripts.config.models import model_languages
        from scripts.launchers.speech.asr.shared import languages

        result = languages.capabilities(
            profile_cfg.AsrStartupEngine.COHERE,
            tts_id=profile_cfg.DEFAULT_MULTILINGUAL_TTS,
            llm_id=profile_cfg.DEFAULT_MULTILINGUAL_LLM,
        )
        self.assertEqual(result["multilingual"]["asr"]["model"], "Cohere Transcribe 2.0")
        self.assertEqual(result["multilingual"]["tts"]["model"], "Supertonic 3")
        self.assertEqual(result["multilingual"]["llm"]["model"], "Gemma 4 E4B")
        self.assertIn("35+", result["multilingual"]["llm"]["notes"])
        self.assertIn("140+", result["multilingual"]["llm"]["notes"])
        self.assertNotIn("audio", str(result["multilingual"]["llm"]).lower())
        self.assertEqual(result["tts"]["default_language"], "fr")
        catalog = model_languages.read_catalog()
        supertonic = next(entry for entry in catalog["models"] if "Supertonic" in entry["name"])
        cohere = next(entry for entry in catalog["models"] if "Cohere" in entry["name"])
        expected_union = set(supertonic["languages"]) | set(cohere["languages"])
        self.assertEqual({row["code"] for row in result["common"]}, expected_union)
        plain = languages.capabilities(
            profile_cfg.AsrStartupEngine.COHERE, tts_id=profile_cfg.DEFAULT_TTS, llm_id=profile_cfg.DEFAULT_LLM
        )
        self.assertEqual({row["code"] for row in plain["common"]}, expected_union)

    def test_a_selected_llm_language_list_does_not_narrow_the_union(self):
        from scripts.launchers.speech.asr.shared import languages

        summary = {"test/llm": {"model": "Test LLM", "languages": ["en", "ja"], "notes": ""}}
        result = languages.capabilities(
            profile_cfg.AsrStartupEngine.COHERE,
            tts_id=profile_cfg.DEFAULT_MULTILINGUAL_TTS,
            llm_id="test/llm",
            sources=languages.CapabilitySources(summaries=summary),
        )
        from scripts.config.models import model_languages

        catalog = model_languages.read_catalog()
        supertonic = next(entry for entry in catalog["models"] if "Supertonic" in entry["name"])
        cohere = next(entry for entry in catalog["models"] if "Cohere" in entry["name"])
        self.assertEqual(
            {row["code"] for row in result["common"]}, set(supertonic["languages"]) | set(cohere["languages"])
        )
        self.assertEqual(result["multilingual"]["llm"]["model"], "Test LLM")


if __name__ == "__main__":
    unittest.main()
