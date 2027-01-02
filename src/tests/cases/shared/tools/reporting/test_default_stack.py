"""The default-stack page is a render of one YAML owner, so its justification cannot drift from its stats."""

import copy
import dataclasses
import unittest

from src.config.shared import default_stack
from src.tools.reporting import default_stack as page


class DefaultStackTests(unittest.TestCase):
    def test_the_committed_page_is_the_render_of_the_current_file(self):
        self.assertEqual(page.OUTPUT.read_text(encoding="utf-8"), page._render(default_stack.load()))

    def test_the_page_names_its_owner_and_the_command_that_writes_it(self):
        text = page._render(default_stack.load())
        self.assertIn("src.tools.reporting.default_stack", text)
        self.assertIn("inference_engines.yaml", text)

    def test_a_changed_stat_changes_the_justification_that_cites_it(self):
        stack = default_stack.load()
        changed = dataclasses.replace(
            stack,
            stats={
                **stack.stats,
                "strata_128k_tok_s": dataclasses.replace(stack.stats["strata_128k_tok_s"], value="11.1 tok/s"),
            },
        )
        self.assertIn("11.1 tok/s", page._render(changed))
        self.assertNotIn("11.1 tok/s", page._render(stack))

    def test_a_changed_pick_changes_the_intro_and_reason_titles(self):
        stack = default_stack.load()
        changed = dataclasses.replace(stack, backend="OtherEngine")
        rendered = page._render(changed)
        self.assertIn("driving OtherEngine on", rendered)
        self.assertIn("**OtherEngine is the faster engine on this pack.**", rendered)

    def test_default_stack_measurements_are_not_restated_in_engine_evidence(self):
        from src.config.shared import inference_engines

        stack = default_stack.load()
        evidence = " ".join(entry.evidence for entry in inference_engines.engines())
        for key in (
            "polystrata_decode_tok_s",
            "polystrata_prefill_tok_s",
            "strata_decode_tok_s",
            "strata_prefill_tok_s",
        ):
            self.assertNotIn(stack.stats[key].value, evidence)

    def test_every_placeholder_in_the_record_resolves(self):
        stack = copy.deepcopy(default_stack.load())
        for text in stack.prose():
            stack.fill(text)

    def test_the_record_carries_every_pick_the_justification_needs(self):
        stack = default_stack.load()
        for pick in (stack.harness, stack.backend, stack.fallback_backend, stack.model):
            self.assertTrue(pick)
        self.assertGreater(stack.context, 0)
        self.assertTrue(stack.reasons and stack.evidence and stack.revisit)


if __name__ == "__main__":
    unittest.main()
