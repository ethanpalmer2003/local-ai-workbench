"""The review config derives one conventional tree and keeps state and log overrides separate."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.config import ReviewConfig


class ReviewConfigTests(unittest.TestCase):
    def test_a_custom_root_derives_the_repository_convention(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = ReviewConfig.for_root(root)
        self.assertEqual(config.source_root, root / "scripts")
        self.assertEqual(config.tests_root, root / "scripts" / "tests")
        self.assertEqual(config.review_root, root / "scripts" / "review")
        self.assertEqual(config.generated_checks_page, config.registries_root / "GENERATED-CHECKS.md")
        self.assertEqual(config.test_prefix, "scripts/tests/")

    def test_the_generic_profile_skips_ai_sections_and_keeps_text_checks(self):
        config = ReviewConfig.for_root(Path("root"))
        self.assertFalse(config.section_enabled("layout"))
        self.assertFalse(config.section_enabled("docs"))
        self.assertTrue(config.section_enabled("unslop"))
        self.assertTrue(config.section_enabled("line length"))

    def test_state_and_log_overrides_keep_generated_pages_on_the_state_root(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            state = root / "var" / "state"
            logs = root / "var" / "logs"
            config = ReviewConfig.for_root(root, state_root=state, logs_root=logs)
        self.assertEqual(config.state_root, state)
        self.assertEqual(config.generated_root, state / "generated")
        self.assertEqual(config.jscpd_output_root, state / "generated" / "shared" / "jscpd")
        self.assertEqual(config.review_logs_root, logs / "shared" / "review")

    def test_a_path_outside_the_root_keeps_its_absolute_form(self):
        config = ReviewConfig.for_root(Path("root"))
        self.assertEqual(config.relative(Path("elsewhere/file.py")), "elsewhere/file.py")


if __name__ == "__main__":
    unittest.main()
