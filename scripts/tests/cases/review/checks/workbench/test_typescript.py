"""TypeScript diagnostics normalize into file:line findings and practice rules catch casts."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.checks.workbench import typescript


class TypeScriptCheckTests(unittest.TestCase):
    def test_tsc_diagnostics_become_file_line_findings(self):
        output = "scripts/ui.js(4,10): error TS2339: Property 'x' does not exist on type 'T'.\n"
        self.assertEqual(
            typescript._normalize_tsc(output), ["scripts/ui.js:4: TS2339 Property 'x' does not exist on type 'T'."]
        )

    def test_type_assertions_explicit_any_and_console_log_are_reported(self):
        folder = Path(tempfile.mkdtemp())
        path = folder / "sample.ts"
        path.write_text("const x = value as string;\nconst y: any = 1;\nconsole.log(x, y);\n", encoding="utf-8")
        found = typescript._practice_issues(path)
        self.assertEqual(len(found), 3)

    def test_clean_typescript_has_no_practice_findings(self):
        folder = Path(tempfile.mkdtemp())
        path = folder / "sample.ts"
        path.write_text("const x: string = value;\n", encoding="utf-8")
        self.assertEqual(typescript._practice_issues(path), [])


if __name__ == "__main__":
    unittest.main()
