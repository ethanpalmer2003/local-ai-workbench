"""Message durability: blocker references resolve and schedule windows stay owned by push_schedule."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.config import project_config as project_cfg
from scripts.review.checks import message_durability


class MessageDurabilityTests(unittest.TestCase):
    def test_existing_repository_messages_pass(self):
        self.assertEqual(message_durability._scan(), [])

    def test_a_missing_module_or_path_in_a_message_is_reported(self):
        text = (
            "export const REASON = 'Run `python -m scripts.review.checks.missing_check` or "
            "see `scripts/missing_file.py`.';\n"
        )
        found = message_durability._message_issues("harness/policies/sample.js", text, project_cfg.BASE_DIR)
        details = " ".join(detail for _, _, detail in found)
        self.assertIn("scripts.review.checks.missing_check", details)
        self.assertIn("scripts/missing_file.py", details)

    def test_a_message_with_working_references_passes(self):
        text = "export const REASON = 'Run `python -m scripts.review.checks.layout`.';\n"
        self.assertEqual(
            message_durability._message_issues("harness/policies/sample.js", text, project_cfg.BASE_DIR), []
        )

    def test_message_extraction_reads_concatenated_and_template_strings(self):
        text = (
            "export const REASON =\n"
            "  'first ' +\n"
            "  'second';\n"
            "export const LONG_REASON = `limit ${LONG_LIMIT} minutes`;\n"
            "export const REGEX = /x/;\n"
        )
        self.assertEqual(
            message_durability._js_strings(text), [(1, "first second"), (4, "limit ${LONG_LIMIT} minutes")]
        )

    def test_restated_push_windows_are_reported(self):
        found = message_durability._schedule_issues(
            "scripts/review/README.md", "The pre-push hook runs every 20 pushes or 24h.\n"
        )
        self.assertEqual(len(found), 1)
        self.assertFalse(
            message_durability._schedule_issues(
                "scripts/review/README.md", "The pre-push hook runs when the push schedule is due.\n"
            )
        )

    def test_a_missing_locale_detail_link_is_reported(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            locale = root / "harness" / "guard-x" / "locale" / "en.json"
            locale.parent.mkdir(parents=True)
            locale.write_text('{"meta": {"detail": "../missing.md"}}\n', encoding="utf-8")
            found = message_durability._locale_issues("harness/guard-x/locale/en.json", locale, root)
        self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()
