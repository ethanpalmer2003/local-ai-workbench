"""Manual full runs refuse: the gate and suite run through the git hooks, not by hand."""

import runpy
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO

from scripts.shared import consent


class ManualRefusalTests(unittest.TestCase):
    def test_only_hook_stages_and_the_review_manual_gates_pass(self):
        for entry in ("scripts.review", "scripts.tests.run"):
            for argv in ([], ["--yes"], ["--manual"]):
                self.assertTrue(consent.full_run_refused(entry, argv), (entry, argv))
            for argv in (["--commit"], ["--push"], ["--all", "--commit"], ["--all", "--push"]):
                self.assertFalse(consent.full_run_refused(entry, argv), (entry, argv))
        for argv in (["--local"], ["--all"]):
            self.assertFalse(consent.full_run_refused("scripts.review", argv), argv)
        for argv in (["--staged"], ["--uncommitted"], ["--unpushed"]):
            self.assertFalse(consent.full_run_refused("scripts.tests.run", argv), argv)
        self.assertTrue(consent.full_run_refused("scripts.tests.run", ["--all"]))
        self.assertTrue(consent.full_run_refused("scripts.tests.run", ["--full"]))
        self.assertTrue(consent.full_run_refused("scripts.review", ["--staged"]))
        self.assertFalse(consent.full_run_refused("other.entry", ["--yes"]))

    def _entry_refuses(self, module: str, arguments: list[str] | None = None) -> str:
        buffer = StringIO()
        original = sys.argv
        sys.argv = [module, *(arguments or [])]
        try:
            with redirect_stdout(buffer), self.assertRaises(SystemExit) as outcome:
                runpy.run_module(module, run_name="__main__", alter_sys=True)
        finally:
            sys.argv = original
        self.assertEqual(outcome.exception.code, 2)
        return buffer.getvalue()

    def test_bare_gate_refuses_with_the_workflow_text(self):
        output = self._entry_refuses("scripts.review")
        self.assertIn("[REFUSE]", output)
        self.assertIn("--yes is not a bypass", output)

    def test_bare_suite_refuses_with_the_workflow_text(self):
        output = self._entry_refuses("scripts.tests.run")
        self.assertIn("[REFUSE]", output)
        self.assertIn("--yes is not a bypass", output)

    def test_yes_does_not_unlock_a_blocked_full_run(self):
        for module in ("scripts.review", "scripts.tests.run"):
            with self.subTest(module=module):
                self.assertIn("--yes is not a bypass", self._entry_refuses(module, ["--yes"]))


if __name__ == "__main__":
    unittest.main()
