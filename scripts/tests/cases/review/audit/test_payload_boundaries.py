"""Payload boundary report: raw JSON parses and loose dict annotations."""

import unittest

from scripts.review.tools import payload_boundaries


class PayloadBoundaryTests(unittest.TestCase):
    def test_python_counts_json_calls_and_loose_dicts(self):
        source = (
            "import json\npayload = json.loads(data)\ndef shape() -> dict[str, object]:\n    return payload.json()\n"
        )
        counts = payload_boundaries._python_counts(source)
        self.assertEqual(counts, {"json": 2, "dict": 1})

    def test_browser_counts_json_reads(self):
        self.assertEqual(
            payload_boundaries._browser_counts("const x = await response.json();\n"), {"json": 1, "dict": 0}
        )

    def test_clean_typed_parser_has_no_counts(self):
        source = "from scripts.shared.io.json_values import object_value\nvalue = object_value(data)\n"
        self.assertEqual(payload_boundaries._python_counts(source), {"json": 0, "dict": 0})


if __name__ == "__main__":
    unittest.main()
