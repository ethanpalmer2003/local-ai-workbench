"""Domain-specific wording belongs in its owner, not in general docs or shared code."""

import ast
import contextlib
import io
import unittest
from pathlib import Path

from scripts.review.audit import general_specific_audit as audit


class GeneralSpecificAuditTests(unittest.TestCase):
    def test_a_domain_term_in_a_general_doc_is_a_hit(self):
        hits = audit._doc_hits(Path("general.md"), "Run the check.\nSlow ASR tests stay in a console.\n")
        self.assertEqual([(number, term) for number, term, _line in hits], [(2, "asr")])

    def test_a_general_doc_without_domain_terms_is_clean(self):
        self.assertEqual(audit._doc_hits(Path("general.md"), "Run the check.\nIt fails loudly.\n"), [])

    def test_a_link_target_naming_a_domain_is_not_a_prose_hit(self):
        hits = audit._doc_hits(Path("general.md"), "See [the guide](launchers/asr/README.md) for the rule.\n")
        self.assertEqual(hits, [])

    def test_a_recorded_exemption_classifies_its_hit(self):
        self.assertIsNotNone(audit._known_doc(".agents/rules/FOLDERS.md", "llamacpp"))
        self.assertIsNone(audit._known_doc(".agents/rules/FOLDERS.md", "asr"))
        self.assertIsNone(audit._known_doc(".agents/skills/custom/failure-modes/SKILL.md", "llama.cpp"))
        self.assertIsNotNone(
            audit._known_code("scripts/review/registries/taxonomies.py", "scripts.benchmarks.speech.asr.coverage")
        )
        self.assertIsNone(audit._known_code("scripts/review/registries/taxonomies.py", "scripts.launchers.sdcpp"))

    def test_a_domain_import_is_a_hit_and_a_shared_import_is_not(self):
        tree = ast.parse("from scripts.launchers.speech.asr.shared import runtime\nfrom scripts.shared import wait\n")
        self.assertEqual(audit._import_hits(tree), ["scripts.launchers.speech.asr.shared"])

    def test_the_live_tree_has_no_unclassified_or_stale_hits(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(audit.main([]), 0, output.getvalue())
        self.assertIn("[OK] General-specific audit", output.getvalue())


if __name__ == "__main__":
    unittest.main()
