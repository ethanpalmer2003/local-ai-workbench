"""Validated JSON helpers accept the named container and reject every other shape."""

import unittest

from scripts.shared.io.json_values import list_value, object_value


class JsonValueTests(unittest.TestCase):
    def test_an_object_passes_through(self):
        self.assertEqual(object_value({"ok": True}), {"ok": True})

    def test_a_non_object_names_the_boundary(self):
        with self.assertRaisesRegex(ValueError, "response: expected a JSON object, got list"):
            object_value([], "response")

    def test_an_array_passes_through(self):
        self.assertEqual(list_value([1, 2]), [1, 2])

    def test_a_non_array_names_the_boundary(self):
        with self.assertRaisesRegex(ValueError, "history: expected a JSON array, got dict"):
            list_value({}, "history")


if __name__ == "__main__":
    unittest.main()
