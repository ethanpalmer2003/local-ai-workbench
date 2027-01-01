"""Every label family uses only the values its owner declares, so a typo cannot pass as a label."""

import unittest

from src.benchmarks.shared.paths import Outcome
from src.benchmarks.speech.asr.coverage import coverage
from src.config import launcher_profiles as profile_cfg
from src.config import launcher_speech as speech_cfg
from src.config.models import api as models
from src.config.models import catalog
from src.config.shared import deferred as parked
from src.config.shared import inference_engines, speech_delivery
from src.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from src.tests.cases.suites import live_frameworks, quick_validation
from src.tests.shared.model_checks import requires_model_check
from src.tests.shared.native_suites import SUITES
from src.tools import probe_runner
from src.tools.reporting import capability_matrix

BUDGET_CLASSES = {"smoke", "probe", "benchmark"}
SECTIONS = {"defaults", "alternatives"}
READINESS = {"resident-validated", "unreviewed", "disabled", "manual", "migrated-not-rerun"}
RUNNERS = {"resident-compare", "file-diagnostic", "gemma-audio-compare", "none"}
TIERS = {"transcription-ready", "broad-coverage", "adaptation-required"}


class LabelVocabularyTests(unittest.TestCase):
    def test_capability_rows_only_use_declared_budget_classes_and_sections(self):
        subjects = {capability.subject for capability in capability_matrix.CAPABILITIES}
        self.assertLessEqual({capability.category for capability in capability_matrix.CAPABILITIES}, BUDGET_CLASSES)
        self.assertLessEqual({capability.section for capability in capability_matrix.CAPABILITIES}, SECTIONS)
        self.assertEqual(len(subjects), len(capability_matrix.CAPABILITIES), "one record per subject")
        self.assertFalse({entry.subject for entry in parked.records() if entry.subject} - subjects)
        self.assertEqual(set(probe_runner.CATEGORY_SECONDS), BUDGET_CLASSES)

    def test_every_suite_and_live_target_comes_from_its_owner(self):
        """a worker is a launcher target plus the desktop client the headless one drives.

        launchers and backend probes must stay disjoint,
        or one test would own two names
        """
        self.assertEqual(SUITES, ("launchers", "backends", "all"))
        self.assertLessEqual(set(live_frameworks.WORKER_TARGETS), set(live_frameworks.LAUNCHER_TARGETS))
        self.assertFalse(set(live_frameworks.LAUNCHER_TARGETS) & set(quick_validation.PROBES))

    def test_profiles_are_declared_by_the_stacks_that_run_them(self):
        for stack in (profile_cfg.KOBOLD_CHAT, profile_cfg.LANGUAGE_PRACTICE):
            with self.subTest(stack=stack.profile):
                self.assertIn(stack.profile, profile_cfg.PROFILE_REQUIREMENTS)
        self.assertEqual(speech_cfg.ASR_SERVICE.engine, profile_cfg.AsrStartupEngine.COHERE)

    def test_profile_requirements_match_the_defaults_they_claim(self):
        agent_profiles = {name for name, row in profile_cfg.PROFILE_REQUIREMENTS.items() if row.agent}
        self.assertEqual(agent_profiles, {"coding"})
        recognition = {name for name, row in profile_cfg.PROFILE_REQUIREMENTS.items() if row.asr}
        self.assertEqual(recognition, {"llm-tts-asr", "tool"})
        self.assertIsNotNone(profile_cfg.LANGUAGE_PRACTICE.asr_engine)
        for stack in (profile_cfg.KOBOLD_CHAT, profile_cfg.LANGUAGE_PRACTICE):
            with self.subTest(stack=stack.profile):
                self.assertTrue(profile_cfg.model_fits_profile(stack.profile, stack.tts_model))

    def test_tts_weights_declare_the_speech_class_the_profile_check_reads(self):
        weights = (".gguf", ".onnx", ".pth", ".safetensors")
        for model in models.models_for("tts"):
            with self.subTest(model=model.label):
                if model.filename is not None and model.filename.endswith(weights):
                    self.assertIn(model.speech_class, catalog.SPEECH_CLASSES)
                else:
                    self.assertIsNone(model.speech_class)
        self.assertEqual(profile_cfg.tts_class_for("tts/breeze-tts-2-q4_0.gguf"), catalog.SpeechClass.VOICE_DESIGN)
        self.assertEqual(profile_cfg.tts_class_for("tts/supertonic-3-q8_0.gguf"), catalog.SpeechClass.FAST_MULTILINGUAL)
        self.assertEqual(profile_cfg.tts_class_for("unknown/model"), catalog.SpeechClass.NONE)

    @requires_model_check
    def test_voice_modes_stay_with_the_model_metadata(self):
        """the framework's own spec is the authority the UI reads for preset vs clone."""
        from src.launchers.speech.both.audiocpp import audiocpp_catalog

        for model in models.models_for("tts"):
            self.assertFalse(hasattr(model, "speech_modes"), model.label)
            if not model.category.startswith("tts") or model.path.suffix != ".gguf" or not model.path.is_file():
                continue
            self.assertIsInstance(audiocpp_catalog._packaged_spec(model.path), dict)

    def test_catalog_categories_mark_what_their_consumer_reads(self):
        """Chat categories drive the practice picker. Projector and embedding stay out of chat."""
        self.assertFalse(any(hasattr(row, "roles") for row in models.MODELS))
        chat = [row for row in models.MODELS if row.category in models.CHAT_CATEGORIES]
        self.assertTrue(chat)
        for row in chat:
            with self.subTest(model=row.label):
                self.assertTrue(row.filename and row.filename.endswith(".gguf"), row.label)
                self.assertIn(row.category, models.CHAT_CATEGORIES)
        self.assertTrue(
            all("mmproj" in (row.filename or "") for row in models.MODELS if row.category == "llm-projector")
        )
        self.assertEqual(
            {row.label for row in models.MODELS if row.category == "embedding"},
            {"llm/embedding/embeddinggemma-2-Q8_0-unsloth.gguf"},
        )
        self.assertEqual(
            {row.label for row in models.MODELS if row.category == "llm-coding"},
            {
                "llm/coding_models/Muse-Glimmer-1.5-30B-UD-IQ3_XXS.gguf",
                "llm/coding_models/Qwen4-35B-A3B-UD-IQ4_XS.gguf",
                "llm/coding_models/Qwen4-35B-A3B-Q8_K_XL-PLE.gguf",
            },
        )
        self.assertEqual(
            {row.label for row in models.MODELS if row.category == "llm-multilingual"},
            {"llm/multilingual_models/gemma-4-E4B-it-IQ4_XS.gguf"},
        )
        self.assertTrue({"llm-chat", "tts-multilingual"} <= set(catalog.CATEGORIES))
        self.assertTrue(any(row.category == "tts-multilingual" for row in models.MODELS))

    def test_delivery_and_speech_classes_keep_their_full_vocabulary(self):
        self.assertEqual(speech_delivery.MODES, ("streaming", "chunked", "whole"))
        self.assertLessEqual(set(speech_delivery.ASR_STREAMING), set(speech_delivery.ASR_CHUNKED))
        self.assertEqual({item.value for item in catalog.SpeechClass}, {"none", "fast-multilingual", "voice-design"})

    def test_run_outcomes_match_the_documented_set(self):
        self.assertEqual(
            {item.value for item in Outcome}, {"verified", "no-gain", "inconclusive", "superseded", "unreviewed"}
        )

    def test_asr_coverage_uses_declared_readiness_and_runner_values_and_covers_every_profile(self):
        rows = coverage()
        self.assertLessEqual({row["status"] for row in rows}, READINESS)
        self.assertLessEqual({row["runner"] for row in rows}, RUNNERS)
        self.assertEqual(len(rows), len({row["engine"] for row in rows}))
        self.assertEqual(set(ASR_FILE_PROFILES) - {row["engine"] for row in rows}, set())

    def test_language_tiers_only_use_declared_tiers(self):
        from src.config.models import model_languages

        catalog = model_languages.read_catalog()
        keys = {key for row in catalog["models"] for key in (row.get("coverage_tiers") or {})}
        self.assertLessEqual(keys, TIERS)

    def test_parked_work_declares_a_kind_and_cause_and_names_real_rows(self):
        entries = parked.records()
        self.assertTrue(entries)
        self.assertLessEqual({entry.kind.value for entry in entries}, {item.value for item in parked.DeferredKind})
        self.assertLessEqual({entry.cause.kind.value for entry in entries}, {item.value for item in parked.CauseKind})
        self.assertTrue(all(entry.cause.detail for entry in entries), "every cause states its detail")
        subjects = {capability.subject for capability in capability_matrix.CAPABILITIES}
        named = {entry.subject for entry in entries if entry.subject}
        self.assertLessEqual(named, subjects)

    def test_engines_use_one_status_vocabulary_and_explained_ones_state_why(self):
        entries = inference_engines.engines()
        self.assertTrue(entries)
        self.assertLessEqual(
            {entry.status.value for entry in entries}, {item.value for item in inference_engines.EngineStatus}
        )
        self.assertLessEqual({entry.family for entry in entries}, {"llm", "speech", "media"})
        self.assertLessEqual({entry.focus for entry in entries}, set(inference_engines.FOCUSES))
        self.assertLessEqual({entry.specificity for entry in entries}, set(inference_engines.SPECIFICITIES))
        self.assertEqual(len({entry.engine for entry in entries}), len(entries), "an engine is listed once")
        for entry in entries:
            with self.subTest(engine=entry.engine):
                if entry.status in inference_engines.EXPLAINED:
                    self.assertTrue(entry.cause and entry.revisit, entry.engine)


if __name__ == "__main__":
    unittest.main()
