"""Measured arm ordering rotates the starting arm across rounds."""

import unittest

from scripts.shared.alternation import measured_order


class AlternationTests(unittest.TestCase):
    def test_two_arms_swap_every_round(self):
        orders = [measured_order(("a", "b"), round_index) for round_index in range(4)]
        self.assertEqual(orders, [("a", "b"), ("b", "a"), ("a", "b"), ("b", "a")])

    def test_three_arms_rotate_their_starting_position(self):
        orders = [measured_order(("a", "b", "c"), round_index) for round_index in range(4)]
        self.assertEqual(orders, [("a", "b", "c"), ("b", "c", "a"), ("c", "a", "b"), ("a", "b", "c")])

    def test_empty_and_single_inputs_are_stable(self):
        self.assertEqual(measured_order([], 3), ())
        self.assertEqual(measured_order(["only"], 7), ("only",))

    def test_an_iterable_is_not_mutated(self):
        items = ["a", "b"]
        self.assertEqual(measured_order(items, 1), ("b", "a"))
        self.assertEqual(items, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
