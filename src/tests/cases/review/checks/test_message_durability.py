"""Message durability: blocker references resolve and schedule windows stay owned by push_schedule."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.config import project_config as project_cfg
from src.review.checks import message_durability
from src.tests.shared.model_free import fixture_processes


class MessageDurabilityTests(unittest.TestCase):
    @fixture_processes()
    def test_existing_repository_messages_pass(self):
        self.assertEqual(message_durability._scan(), [])

    def test_a_missing_module_or_path_in_a_message_is_reported(self):
        text = (
            "export const REASON = 'Run `python -m src.review.checks.missing_check` or see `src/missing_file.py`.';\n"
        )
        found = message_durability._message_issues("harness/policies/sample.js", text, project_cfg.BASE_DIR)
        details = " ".join(detail for _, _, detail in found)
        self.assertIn("src.review.checks.missing_check", details)
        self.assertIn("src/missing_file.py", details)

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
            "src/review/README.md", "The pre-push hook runs every 20 pushes or 24h.\n"
        )
        self.assertEqual(len(found), 1)
        self.assertFalse(
            message_durability._schedule_issues(
                "src/review/README.md", "The pre-push hook runs when the push schedule is due.\n"
            )
        )

    def test_a_bare_refusal_and_a_short_circuited_chain_are_reported(self):
        bare = message_durability._refusal_detail_issues(
            "harness/policies/sample.js", "export const REASON = 'blocked';\nfunction refusal() { return REASON; }\n"
        )
        self.assertEqual(len(bare), 1)
        self.assertIn("withMatch", bare[0][2])
        specific = "function refusal() { return withMatch(REASON, command); }\n"
        self.assertEqual(message_durability._refusal_detail_issues("harness/policies/sample.js", specific), [])
        chain = "export function firstRefusal(call) {\n  return a(call) || b(call);\n}\n"
        self.assertTrue(message_durability._chain_issues("harness/policies/support/refusal_chain.js", chain))
        good = "export function firstRefusal(call) {\n  return [a(call), b(call)].filter(Boolean).join('\\n');\n}\n"
        self.assertEqual(message_durability._chain_issues("harness/policies/support/refusal_chain.js", good), [])
        custom = "function refusal(matches) { return matches.join('; '); }\n"
        self.assertEqual(len(message_durability._custom_builder_issues("harness/policies/sample.js", custom)), 1)
        blocker = "const blocker = BLOCKER_PATTERNS.find((item) => item.pattern.test(text));\n"
        self.assertEqual(len(message_durability._blocker_issues("harness/policies/blocker_gate.js", blocker)), 1)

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
