"""Commit messages are tracked forever: overlay terms and env secrets must never enter one."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review.tools import commit_privacy


class CommitPrivacyTests(unittest.TestCase):
    def _terms(self, folder: Path) -> tuple[list[str], list[tuple[str, str]]]:
        overlay = folder / "models.overlay.yaml"
        overlay.write_text(
            "models:\n"
            "- label: sdcpp/private-model-x\n"
            "  filename: lora/private-model-x.safetensors\n"
            "  source_page: https://example.test/models/123/quorbin-zelphar\n",
            encoding="utf-8",
        )
        env = folder / ".env"
        env.write_text("EXAMPLE_TOKEN=supersecretvalue\nSHORT=abc\n# comment\n", encoding="utf-8")
        return commit_privacy._private_terms(overlay, env)

    def test_overlay_terms_and_secrets_are_loaded(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        self.assertIn("sdcpp/private-model-x", terms)
        self.assertIn("private-model-x.safetensors", terms)
        self.assertIn("quorbin", terms)
        self.assertIn("zelphar", terms)
        self.assertNotIn("sdcpp", terms)
        self.assertNotIn("model", terms)
        self.assertNotIn("https", terms)
        self.assertNotIn("example", terms)
        self.assertNotIn("test", terms)
        self.assertEqual(secrets, [("EXAMPLE_TOKEN", "supersecretvalue")])

    def test_a_message_naming_an_overlay_term_is_refused(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        findings = commit_privacy._find_leaks(
            "Remove sdcpp/private-model-x entry", terms, secrets, Path("COMMIT_EDITMSG")
        )
        self.assertEqual(len(findings), 1)
        self.assertIn("COMMIT_EDITMSG:1: overlay term 'sdcpp/private-model-x'", findings[0])

    def test_a_message_naming_only_a_name_is_refused(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        findings = commit_privacy._find_leaks("Tweak the quorbin preset", terms, secrets, Path("COMMIT_EDITMSG"))
        self.assertEqual(len(findings), 1)
        self.assertIn("quorbin", findings[0])

    def test_a_message_with_a_secret_value_is_refused_by_key_name_only(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        findings = commit_privacy._find_leaks("Rotate supersecretvalue today", terms, secrets, Path("COMMIT_EDITMSG"))
        self.assertEqual(len(findings), 1)
        self.assertIn("EXAMPLE_TOKEN", findings[0])
        self.assertNotIn("supersecretvalue", findings[0])

    def test_a_message_with_a_home_path_is_refused(self):
        sep = chr(92)
        message = f"See C:{sep}Users{sep}example{sep}private{sep}thing"
        findings = commit_privacy._find_leaks(message, [], [], Path("COMMIT_EDITMSG"))
        self.assertEqual(len(findings), 1)
        self.assertIn("home path", findings[0])

    def test_common_words_and_token_prefixes_pass(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        message = "Commit the completed quorbinship cleanup and private style pass"
        self.assertEqual(commit_privacy._find_leaks(message, terms, secrets, Path("COMMIT_EDITMSG")), [])

    def test_a_clean_message_passes(self):
        with TemporaryDirectory() as folder:
            terms, secrets = self._terms(Path(folder))
        self.assertEqual(
            commit_privacy._find_leaks("Fix the parser edge case", terms, secrets, Path("COMMIT_EDITMSG")), []
        )


if __name__ == "__main__":
    unittest.main()
