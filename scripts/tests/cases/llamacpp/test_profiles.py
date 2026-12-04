"""Qwen4 repo work reuses the default recipe and changes only the context."""

import unittest

from scripts.config.shared import contexts
from scripts.launchers.llamacpp import llamacpp_profiles as profiles


class Qwen4ProfileTests(unittest.TestCase):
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

    def test_swift_arms_share_settings_and_differ_by_weights(self):
        ista = profiles.SWIFT_INKLING_IQ3_S
        swift = profiles.SWIFT_INKLING_IQ3_XXS
        self.assertEqual(ista.ini, swift.ini)
        self.assertEqual(ista.extra_args, swift.extra_args)
        self.assertNotEqual(ista.model, swift.model)


if __name__ == "__main__":
    unittest.main()
