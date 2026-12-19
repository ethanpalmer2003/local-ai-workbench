"""Every label family uses only the values its owner declares, so a typo cannot pass as a label."""

import unittest

from scripts.benchmarks.shared.paths import Outcome
from scripts.benchmarks.speech.asr.coverage import coverage
from scripts.config import launcher_profiles as profile_cfg
from scripts.config import launcher_speech as speech_cfg
from scripts.config.models import api as models
from scripts.config.models import catalog
from scripts.config.shared import deferred as parked
from scripts.config.shared import inference_engines, speech_delivery
from scripts.config.speech.asr.file_profiles import ASR_FILE_PROFILES
from scripts.tests.cases.suites import live_frameworks, quick_validation
from scripts.tests.shared.model_checks import requires_model_check
from scripts.tests.shared.native_suites import SUITES
from scripts.tools import probe_runner
from scripts.tools.reporting import capability_matrix

BUDGET_CLASSES = {"smoke", "probe", "benchmark"}
SECTIONS = {"defaults", "alternatives"}
READINESS = {"resident-validated", "unreviewed", "disabled", "manual", "migrated-not-rerun"}
RUNNERS = {"resident_compare", "file_diagnostic", "gemma_audio_compare", "none"}
TIERS = {"transcription_ready", "broad_coverage", "adaptation_required"}


class LabelVocabularyTests(unittest.TestCase):
    def test_capability_rows_only_use_declared_budget_classes_and_sections(self):
        subjects = {subject for subject, _ in capability_matrix.CAPABILITIES}
        self.assertLessEqual(set(capability_matrix.CATEGORY.values()), BUDGET_CLASSES)
        self.assertLessEqual(set(capability_matrix.SECTION.values()), SECTIONS)
        self.assertEqual(set(capability_matrix.CATEGORY), subjects)
        self.assertEqual(set(capability_matrix.SECTION), subjects)
        self.assertFalse({entry.subject for entry in parked.records() if entry.subject} - subjects)
        self.assertEqual(set(probe_runner.CATEGORY_SECONDS), BUDGET_CLASSES)

    def test_every_suite_and_live_target_comes_from_its_owner(self):
        """a worker is a launcher target plus the desktop client the headless one drives.

        launchers and backend probes must stay disjoint,
        or one test would own two names
        """
        self.assertEqual(SUITES, ("launchers", "backends", "all"))
        self.assertLessEqual(set(live_frameworks.WORKER_TARGETS) - {"dsh"}, set(live_frameworks.LAUNCHER_TARGETS))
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
        self.assertEqual(recognition, {"llm_tts_asr", "tool"})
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
        self.assertEqual(
            profile_cfg.tts_class_for("speech/both/audiocpp/breeze-tts-2-q4_0"), catalog.SpeechClass.VOICE_DESIGN
        )
        self.assertEqual(
            profile_cfg.tts_class_for("speech/both/audiocpp/supertonic-3-q8_0"), catalog.SpeechClass.FAST_MULTILINGUAL
        )
        self.assertEqual(profile_cfg.tts_class_for("unknown/model"), catalog.SpeechClass.NONE)

    @requires_model_check
    def test_voice_modes_stay_with_the_model_metadata(self):
        """the framework's own spec is the authority the UI reads for preset vs clone."""
        from scripts.launchers.speech.both.audiocpp import audiocpp_catalog

        for model in models.models_for("tts"):
            self.assertFalse(hasattr(model, "speech_modes"), model.label)
            if (
                not model.label.startswith("speech/both/audiocpp/")
                or model.path.suffix != ".gguf"
                or not model.path.is_file()
            ):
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
            {"embeddings/embeddinggemma-2-Q8_0-unsloth"},
        )
        self.assertEqual(
            {row.label for row in models.MODELS if row.category == "llm-coding"},
            {
                "llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS",
                "strata/Qwen4-35B-A3B-UD-IQ4_XS",
                "strata/Qwen4-35B-A3B-UD-Q8_K_XL-PLE",
                "strata/Swift-Qwen4-35B-A3B-GSQ-RCO-IQ3_S",
            },
        )
        self.assertEqual(
            {row.label for row in models.MODELS if row.category == "llm-multilingual"},
            {"llamacpp/gemma-4-E4B-it-IQ4_XS"},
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
        from scripts.config.models import model_languages

        catalog = model_languages.read_catalog()
        keys = {key for row in catalog["models"] for key in (row.get("coverage_tiers") or {})}
        self.assertLessEqual(keys, TIERS)

    def test_parked_work_declares_a_kind_and_cause_and_names_real_rows(self):
        entries = parked.records()
        self.assertTrue(entries)
        self.assertLessEqual({entry.kind.value for entry in entries}, {item.value for item in parked.DeferredKind})
        self.assertLessEqual({entry.cause.value for entry in entries}, {item.value for item in parked.DeferredCause})
        self.assertLessEqual(
            {entry.wait.value for entry in entries if entry.wait}, {item.value for item in parked.DeferredWait}
        )
        subjects = {subject for subject, _ in capability_matrix.CAPABILITIES}
        named = {entry.subject for entry in entries if entry.subject}
        self.assertLessEqual(named, subjects)

    def test_engines_use_one_status_vocabulary_and_a_parked_one_states_why(self):
        entries = inference_engines.engines()
        self.assertTrue(entries)
        self.assertLessEqual(
            {entry.status.value for entry in entries}, {item.value for item in inference_engines.EngineStatus}
        )
        self.assertLessEqual(
            {entry.wait.value for entry in entries if entry.wait}, {item.value for item in inference_engines.EngineWait}
        )
        self.assertEqual(len({entry.engine for entry in entries}), len(entries), "an engine is listed once")
        for entry in entries:
            with self.subTest(engine=entry.engine):
                if entry.status in {inference_engines.EngineStatus.BROKEN, inference_engines.EngineStatus.BLOCKED}:
                    self.assertTrue(entry.cause and entry.revisit, entry.engine)


if __name__ == "__main__":
    unittest.main()
