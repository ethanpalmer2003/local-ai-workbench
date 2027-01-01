"""The hook-stage inventory finds every live use. The report is computed, never written down."""

import unittest

from src.review.registries import manual_gates


class HookStageInventoryTests(unittest.TestCase):
    def test_both_guarded_entry_points_call_the_guard(self):
        guards = {use.file for use in manual_gates._usages() if use.kind == "guard"}
        self.assertEqual(guards, {"src/review/__main__.py", "src/tests/run.py"})

    def test_the_definition_is_owned_once(self):
        definitions = [use for use in manual_gates._usages() if use.kind == "definition"]
        self.assertEqual(len(definitions), 1)
        self.assertEqual(definitions[0].file, "src/shared/consent.py")


if __name__ == "__main__":
    unittest.main()
