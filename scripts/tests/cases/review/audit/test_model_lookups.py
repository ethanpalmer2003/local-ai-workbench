"""Model-lookup audit rejects inline models_for filters that reinvent catalog helpers."""

import io
import unittest
from contextlib import redirect_stdout

from scripts.review.audit import model_lookups


class ModelLookupTests(unittest.TestCase):
    def test_an_inline_group_filter_is_reported(self):
        source = (
            "def pick(rows):\n    return next((r for r in models_for('videogen') if r.group == 'videogen'), None)\n"
        )
        found = model_lookups._findings_for("pick.py", source)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].line, 2)

    def test_an_inline_filename_filter_is_reported(self):
        source = (
            "def pick(cfg):\n"
            "    return [r for r in cfg.models_for('videogen') if (r.filename or '').startswith('unet/')]\n"
        )
        self.assertEqual(len(model_lookups._findings_for("pick.py", source)), 1)

    def test_the_catalog_helper_is_not_reported(self):
        source = "def pick(cfg):\n    return cfg.first_by_filename_prefix('videogen', 'unet/')\n"
        self.assertEqual(model_lookups._findings_for("pick.py", source), [])

    def test_plain_iteration_is_not_reported(self):
        source = "def count(cfg):\n    return sum(1 for row in cfg.models_for('tts'))\n"
        self.assertEqual(model_lookups._findings_for("pick.py", source), [])

    def test_main_fails_on_a_finding_and_passes_clean(self):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = model_lookups.main([], scan=lambda: ["pick.py:2: inline models_for lookup"])
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] Model lookups", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
