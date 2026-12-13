"""The shared progress bar: wrapping a loop changes nothing but its announcing."""

import unittest

from scripts.shared.progress import progress


class ProgressTests(unittest.TestCase):
    def test_the_bar_yields_every_item_in_order(self):
        self.assertEqual(list(progress([1, 2, 3], "items")), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
