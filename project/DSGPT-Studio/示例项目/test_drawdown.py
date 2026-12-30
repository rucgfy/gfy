import unittest

from drawdown import max_drawdown


class DrawdownTests(unittest.TestCase):
    def test_trough_after_peak(self):
        self.assertAlmostEqual(max_drawdown([80, 120, 90, 110, 60, 200]), 0.5)

    def test_rising(self):
        self.assertEqual(max_drawdown([10, 11, 15]), 0)

    def test_single_value(self):
        self.assertEqual(max_drawdown([5]), 0)

    def test_bad_input(self):
        for values in ([], [0], [10, -1], [float("nan")], [float("inf")]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                max_drawdown(values)
