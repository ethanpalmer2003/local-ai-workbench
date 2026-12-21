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

    def test_all_coding_profiles_default_to_repo_work(self):
        for name, profile in profiles.LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertEqual(profile.extra_args["ctx-size"], str(contexts.REPO_WORK))

    def test_qwen4_defaults_enable_mtp_and_ngram(self):
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-type"], "draft-mtp,ngram-mod")
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-draft-n-max"], "2")
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["spec-ngram-mod-n-match"], "24")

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
