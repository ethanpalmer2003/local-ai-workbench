"""Qwen4 repo work reuses the default recipe and changes only the context."""

import unittest

from scripts.config import models as model_cfg
from scripts.config.shared import contexts
from scripts.launchers.llamacpp import llamacpp_profiles as profiles


class Qwen4ProfileTests(unittest.TestCase):
    def test_qwen4_names_the_strata_q4_catalog_entry(self):
        label = "strata/Qwen4-35B-A3B-UD-Q4_K_XL"
        self.assertEqual(profiles.QWEN4_DEFAULTS.model, label)
        self.assertTrue(model_cfg.path(label).is_file())

    def test_every_profile_names_a_catalog_entry(self):
        # - a label, not a basename: a profile follows its model to another owner group
        for name, profile in profiles.ALL_LLAMACPP_PROFILES.items():
            with self.subTest(name=name):
                self.assertTrue(model_cfg.path(profile.model).name.endswith(".gguf"))

    def test_qwen4_keeps_a_fit_share_of_experts_on_the_cpu(self):
        # - 41 layers: 20 layers' experts on the CPU leaves about 15.3 GB of weights on the 16 GB card
        self.assertEqual(profiles.QWEN4_DEFAULTS.extra_args["n-cpu-moe"], "20")

    def test_repo_profile_is_the_defaults_with_only_a_context_change(self):
        defaults = profiles.QWEN4_DEFAULTS
        repo = profiles.QWEN4_REPO
        self.assertEqual(defaults.extra_args["ctx-size"], str(contexts.QUICK))
        self.assertEqual(repo.extra_args, {**defaults.extra_args, "ctx-size": str(contexts.REPO_WORK)})
        self.assertEqual(repo.flags, defaults.flags)
        self.assertEqual(repo.ini, defaults.ini)
        self.assertEqual(repo.model, defaults.model)

    def test_both_qwen4_profiles_are_launchable(self):
        self.assertIs(profiles.LLAMACPP_PROFILES["qwen4"], profiles.QWEN4_DEFAULTS)
        self.assertIs(profiles.LLAMACPP_PROFILES["qwen4-repo"], profiles.QWEN4_REPO)

    def test_qwen4_defaults_enable_mtp_and_ngram(self):
        for profile in (profiles.QWEN4_DEFAULTS, profiles.QWEN4_REPO):
            self.assertEqual(profile.extra_args["spec-type"], "draft-mtp,ngram-mod")
            self.assertEqual(profile.extra_args["spec-draft-n-max"], "2")
            self.assertEqual(profile.extra_args["spec-ngram-mod-n-match"], "24")

    def test_ngram_values_are_the_engine_defaults_not_a_fitted_sweep(self):
        # - the profile pins these so an upstream default change cannot move them silently. That only
        #   holds while they still equal the engine's documented defaults
        ngram_defaults = {"spec-ngram-mod-n-min": "48", "spec-ngram-mod-n-max": "64", "spec-ngram-mod-n-match": "24"}
        for profile in (profiles.QWEN4_DEFAULTS, profiles.QWEN4_REPO):
            for name, value in ngram_defaults.items():
                self.assertEqual(profile.extra_args[name], value, name)

    def test_model_path_accepts_a_label_a_basename_and_an_absolute_path(self):
        from scripts.config import project_config as project_cfg
        from scripts.launchers.llamacpp.llamacpp import _model_path

        label = "llamacpp/unsloth_Inkling-2-Mini-UD-IQ3_XXS"
        absolute = model_cfg.path(label)
        self.assertEqual(_model_path(label), absolute)
        self.assertEqual(_model_path(str(absolute)), absolute)
        self.assertEqual(
            _model_path("Inkling-2-Mini-UD-IQ3_XXS.gguf"),
            project_cfg.LLMS_CODING_MODELS_DIR / "Inkling-2-Mini-UD-IQ3_XXS.gguf",
        )

    def test_swift_arms_share_settings_and_differ_by_weights(self):
        ista = profiles.SWIFT_INKLING_IQ3_S
        swift = profiles.SWIFT_INKLING_IQ3_XXS
        self.assertEqual(ista.ini, swift.ini)
        self.assertEqual(ista.extra_args, swift.extra_args)
        self.assertNotEqual(ista.model, swift.model)


if __name__ == "__main__":
    unittest.main()
