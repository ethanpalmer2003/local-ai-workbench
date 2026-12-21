"""Coding profiles default to the 128K repo context."""

import unittest

from scripts.config.llamacpp import profiles as profiles
from scripts.config.models import api as model_cfg
from scripts.config.shared import contexts


class Qwen4ProfileTests(unittest.TestCase):
    def test_qwen4_names_the_strata_q4_catalog_entry(self):
        label = "llamacpp/Qwen4-35B-A3B-UD-IQ4_XS"
        self.assertEqual(profiles.QWEN4_DEFAULTS.model, label)
        self.assertTrue(model_cfg.path(label).is_file())

    def test_every_profile_names_a_catalog_entry(self):
        """a label, not a basename: a profile follows its model to another owner group."""
        for name, profile in profiles.ALL_LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertTrue(model_cfg.path(profile.model).name.endswith(".gguf"))

    def test_qwen4_keeps_a_fit_share_of_experts_on_the_cpu(self):
        """20 expert layers on CPU is a fit choice, not a measured VRAM total."""
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["n-cpu-moe"], "20")

    def test_all_coding_profiles_default_to_repo_work(self):
        for name, profile in profiles.LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertEqual(profile.extra_args["ctx-size"], str(contexts.REPO_WORK))

    def test_coding_profiles_are_launchable(self):
        self.assertIs(profiles.LLAMACPP_PROFILES["qwen4"], profiles.QWEN4_DEFAULTS)
        self.assertIs(profiles.LLAMACPP_PROFILES["glimmer"], profiles.GLIMMER_DEFAULTS)

    def test_qwen4_defaults_enable_mtp_and_ngram(self):
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-type"], "draft-mtp,ngram-mod")
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-draft-n-max"], "2")
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-ngram-mod-n-match"], "24")

    def test_ngram_values_are_the_engine_defaults_not_a_fitted_sweep(self):
        """the profile pins these so an upstream default change cannot move them silently. That only.

        holds while they still equal the engine's
        documented defaults.
        """
        ngram_defaults = {"spec-ngram-mod-n-min": "48", "spec-ngram-mod-n-max": "64", "spec-ngram-mod-n-match": "24"}
        for name, value in ngram_defaults.items():
            self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args[name], value, name)

    def test_model_path_accepts_a_label_a_basename_and_an_absolute_path(self):
        from scripts.config import project_config as project_cfg
        from scripts.launchers.llamacpp.llamacpp import _model_path

        label = "llamacpp/gemma-4-E4B-it-IQ4_XS"
        absolute = model_cfg.path(label)
        self.assertEqual(_model_path(label), absolute)
        self.assertEqual(_model_path(str(absolute)), absolute)
        self.assertEqual(
            _model_path("gemma-4-E4B-it-IQ4_XS.gguf"), project_cfg.LLMS_CODING_MODELS_DIR / "gemma-4-E4B-it-IQ4_XS.gguf"
        )


if __name__ == "__main__":
    unittest.main()
