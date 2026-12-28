"""The examples page covers every check the review README names, and its templates still exist.

`row name -> module` maps a row to the module whose template it quotes. A `None` module means a tool
covers the message. The jscpd text lives in the lists wrapper, not under checks. A row with no module
must name where its message comes from, so nobody reads a paraphrase as a quote.
"""

import re
import unittest

from scripts.config import project_config as project_cfg

REVIEW = project_cfg.SCRIPTS_DIR / "review"
CHECKS_DIR = REVIEW / "checks"

CHECKS: dict[str, str | None] = {
    "annotations": "style/annotations",
    "line_length": "style/line_length",
    "bare_any": "style/bare_any",
    "type_casts": "style/type_casts",
    "json_boundaries": "style/json_boundaries",
    "typescript": "workbench/typescript",
    "layout": "layout",
    "owned_tokens": "owned_tokens",
    "one_way": "one_way",
    "option_sprawl": "option_sprawl",
    "visibility_audit": "visibility_audit",
    "duplicates": None,
    "model_lookups": "model_lookups",
    "docs": "docs",
    "ruff": None,
    "basedpyright": None,
    "model_references": None,
    "frontend_wiring": "workbench/frontend_core",
    "inventory_code": "inventory_code",
    "typography": "prose/typography",
    "yaml_style": "yaml_style",
    "semicolons": "style/semicolons",
    "unslop": "prose/unslop",
    "technical_writing": "prose/technical_writing",
    "comments": "style/comments",
    "docstrings": "docstrings",
    "prose_economy": "prose/prose_economy",
    "commit_message": "prose/commit_message",
    "skip_policy": "skip_policy",
    "version_pins": "version_pins",
    "message_durability": "message_durability",
    "spellings": "prose/spellings",
    "dead_code": None,
    "package_audit": None,
    "network_timeouts": "network_timeouts",
    "overlay_access": "overlay_access",
    "similarity": None,
}

OWNER_WORDS = ("ruff", "basedpyright", "vulture", "deptry", "jscpd", "names the")


def rows() -> dict[str, list[str]]:
    table: dict[str, list[str]] = {}
    for line in (REVIEW / "EXAMPLES.md").read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0] not in {"Check", "---"} and not set(cells[0]) <= {"-"}:
            table[cells[0]] = cells[1:]
    return table


def named_checks() -> set[str]:
    """The checks the review README lists, by the module stem or tool name it uses."""
    text = (REVIEW / "README.md").read_text(encoding="utf-8")
    return {match.lower() for match in re.findall(r"^- `([A-Za-z_]+)(?:\.py)?`", text, re.MULTILINE)}


class ExamplesPageTests(unittest.TestCase):
    def test_every_check_in_the_readme_has_a_row(self):
        missing = named_checks() - set(rows())
        self.assertEqual(missing, set(), "add a row to scripts/review/EXAMPLES.md")

    def test_every_row_names_a_check_this_test_knows(self):
        self.assertEqual(set(rows()) - set(CHECKS), set(), "name the module or tool the row quotes")

    def test_a_quoted_template_still_exists_in_its_checker(self):
        """inventory_code lives under audit/, the rest under checks/."""
        for name, module in CHECKS.items():
            if module is None:
                continue
            cell = rows()[name][1]
            chunks = [chunk.strip(" `") for chunk in cell.split("...")]
            chunks = [chunk for chunk in chunks if len(chunk.strip()) >= 2]
            candidates = [
                CHECKS_DIR / f"{module}.py",
                REVIEW / "audit" / f"{module}.py",
                REVIEW / "audit" / "windows" / f"{module}.py",
                REVIEW / "tools" / f"{module}.py",
            ]
            source = next(path for path in candidates if path.is_file()).read_text(encoding="utf-8")
            for chunk in chunks:
                self.assertIn(chunk, source, f"{name}: rewrite the row or the message it quotes")

    def test_a_row_without_a_quote_says_where_its_message_comes_from(self):
        for name, module in CHECKS.items():
            if module is not None:
                continue
            cell = rows()[name][1].lower()
            self.assertTrue(any(word in cell for word in OWNER_WORDS), f"{name}: name the tool or say 'names the'")


if __name__ == "__main__":
    unittest.main()
