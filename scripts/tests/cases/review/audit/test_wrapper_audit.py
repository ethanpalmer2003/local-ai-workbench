"""Wrapper audit reports one-caller forwarding wrappers and tiny single-export modules."""

import ast
import unittest
from collections import Counter

from scripts.review.tools import wrapper_audit


class WrapperAuditTests(unittest.TestCase):
    def test_a_forwarding_wrapper_is_recognized_and_reported_with_low_call_count(self):
        source = "def wrapper(a, b):\n    return target(a, b)\n"
        tree = ast.parse(source)
        rows = wrapper_audit._candidates("module.py", tree, source, Counter(target=1))
        self.assertTrue(any("wrapper forwards to target" in row for row in rows))

    def test_a_body_doing_extra_work_is_not_a_forwarding_wrapper(self):
        source = "def wrapper(a):\n    value = a + 1\n    return target(value)\n"
        tree = ast.parse(source)
        rows = wrapper_audit._candidates("module.py", tree, source, Counter(wrapper=1))
        self.assertFalse(any("forwards" in row for row in rows))

    def test_a_tiny_single_export_module_is_reported(self):
        source = "def only(a):\n    return a\n"
        tree = ast.parse(source)
        rows = wrapper_audit._candidates("module.py", tree, source, Counter(only=5))
        self.assertTrue(any("tiny module with one public definition only" in row for row in rows))


if __name__ == "__main__":
    unittest.main()
