"""The harness coverage page matches adapter imports and declared host capabilities."""

import unittest

from scripts.tools.reporting import harness_coverage


class HarnessCoverageTests(unittest.TestCase):
    def test_the_page_matches_the_adapters(self):
        self.assertEqual(harness_coverage._render(), harness_coverage.PAGE.read_text(encoding="utf-8"))

    def test_metadata_names_every_policy_module(self):
        declared = set(harness_coverage.POLICY_BRANCHES) | set(harness_coverage.SUPPORT_MODULES)
        self.assertEqual(declared, set(harness_coverage._policy_names()))

    def test_freehand_marks_unwired_branches(self):
        _, adapters, capabilities = harness_coverage.HARNESSES["FreeHand"]
        self.assertEqual(harness_coverage._status("commit_chain", adapters, capabilities), "yes")
        self.assertEqual(harness_coverage._status("deep_scan", adapters, capabilities), "partial")
        self.assertEqual(harness_coverage._status("third_party_write", adapters, capabilities), "no")
        self.assertEqual(harness_coverage._status("retrieval_gate", adapters, capabilities), "no")

    def test_lifecycle_capabilities_gate_the_turn_policies(self):
        _, freehand_adapters, freehand_capabilities = harness_coverage.HARNESSES["FreeHand"]
        self.assertEqual(harness_coverage._status("response_check", freehand_adapters, freehand_capabilities), "no")
        _, codex_adapters, codex_capabilities = harness_coverage.HARNESSES["Codex"]
        self.assertEqual(harness_coverage._status("response_check", codex_adapters, codex_capabilities), "yes")
        self.assertEqual(harness_coverage._status("retrieval_gate", codex_adapters, codex_capabilities), "yes")
