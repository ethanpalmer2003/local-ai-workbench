"""The general-versus-specific audit flags domain terms in general docs and domain imports in shared code."""

import ast
import unittest
from pathlib import Path

from scripts.tools.diagnostics import general_specific_audit as audit


class GeneralSpecificAuditTests(unittest.TestCase):
    def test_a_domain_term_in_a_general_doc_is_a_hit(self):
        hits = audit.doc_hits(Path("general.md"), "Run the check.\nSlow ASR tests stay in a console.\n")
        self.assertEqual([(number, term) for number, term, _line in hits], [(2, "asr")])

    def test_a_general_doc_without_domain_terms_is_clean(self):
        self.assertEqual(audit.doc_hits(Path("general.md"), "Run the check.\nIt fails loudly.\n"), [])

    def test_a_domain_import_is_a_hit_and_a_shared_import_is_not(self):
        tree = ast.parse("from scripts.launchers.asr.shared import runtime\nfrom scripts.shared import wait\n")
        self.assertEqual(audit.import_hits(tree), ["scripts.launchers.asr.shared"])


if __name__ == "__main__":
    unittest.main()
