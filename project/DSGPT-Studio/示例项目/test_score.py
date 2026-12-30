import unittest
from score import clamp

class ScoreTests(unittest.TestCase):
    def test_low(self):
        self.assertEqual(clamp(-3), 0)

    def test_high(self):
        self.assertEqual(clamp(108), 100)

    def test_normal(self):
        self.assertEqual(clamp(66.5), 66.5)
