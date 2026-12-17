"""A Guarded row in the failure register links the file that holds its guard."""

import tempfile
import unittest
from pathlib import Path

from scripts.review.checks import docs


class GuardLinkTests(unittest.TestCase):
    def test_the_register_split_is_the_one_the_check_reads(self):
        text = (docs.project_cfg.BASE_DIR / docs.FAILURE_REGISTER).read_text(encoding="utf-8")
        self.assertIn("## Guarded", text)
        self.assertIn("## Unguarded", text)

    def test_every_guarded_row_links_an_existing_file(self):
        self.assertEqual(docs._guard_reference_issues(), [])

    def test_every_unguarded_row_names_a_known_kind(self):
        text = (docs.project_cfg.BASE_DIR / docs.FAILURE_REGISTER).read_text(encoding="utf-8")
        section = text.split("## Unguarded", 1)[1]
        kinds = {"agent process", "judgment", "conversation", "overlay history", "external artifact"}
        rows = [
            line for line in section.splitlines() if line.startswith("|") and not set(line.strip()) <= {"|", "-", " "}
        ]
        self.assertGreater(len(rows), 1)
        for line in rows[1:]:
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            self.assertEqual(len(cells), 4, line)
            kind = cells[3].split("`")[1]
            self.assertIn(kind, kinds, line)

    def test_a_guarded_row_without_a_test_reference_is_refused(self):
        original = docs.FAILURE_REGISTER
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "FAILURES.md"
            guard = Path(folder) / f"{Path(folder).name}_guard.py"
            guard.write_text("VALUE = 1\n", encoding="utf-8")
            path.write_text(
                "# Failure modes\n\n## Guarded\n\n| Symptom | Root cause | Guard |\n| --- | --- | --- |\n"
                f"| a row | a cause | [guard]({guard.name}) |\n",
                encoding="utf-8",
            )
            try:
                docs.FAILURE_REGISTER = str(path)
                issues = docs._guard_reference_issues()
            finally:
                docs.FAILURE_REGISTER = original
        self.assertIn("has no test reference", issues[0])

    def test_a_guarded_row_without_a_link_is_refused(self):
        original = docs.FAILURE_REGISTER
        try:
            docs.FAILURE_REGISTER = "scripts/tests/cases/review/checks/fixture-register.md"
            fixture = docs.project_cfg.BASE_DIR / docs.FAILURE_REGISTER
            fixture.parent.mkdir(parents=True, exist_ok=True)
            fixture.write_text(
                "# Failure modes\n\n## Guarded\n\n| Symptom | Root cause | Guard |\n| --- | --- | --- |\n"
                "| a row | a cause | refuses it |\n",
                encoding="utf-8",
            )
            try:
                issues = docs._guard_reference_issues()
            finally:
                fixture.unlink()
            self.assertIn("links no guard file", issues[0])
        finally:
            docs.FAILURE_REGISTER = original
