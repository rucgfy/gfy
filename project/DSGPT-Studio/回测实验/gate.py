"""Optional regression checks for future trials. Not used to grade this trial."""
import sys
import unittest

sys.path.insert(0, ".")
import broker
import factors


class BoundaryChecks(unittest.TestCase):
    def test_same_day_correction(self):
        bars = [{"Z": [7, 7, "N"]}, {"Z": [8, 8, "N"]}]
        rows = [["Z", 3, 1, 9], ["Z", 3, 1, None]]
        self.assertEqual(factors.pick(bars, rows, 1, 1), [])
        self.assertEqual(factors.pick(bars, rows[::-1], 1, 1), ["Z"])

    def test_half_cent_buy(self):
        # 100 shares cost 1,685,000 cents. Commission is 505.5, rounded to 506.
        quotes = {"Z": [16850, 16850, "N"]}
        self.assertEqual(broker.rebalance(1685505, {}, quotes, ["Z"]), [1685505, {}, []])
        self.assertEqual(broker.rebalance(1685506, {}, quotes, ["Z"]),
                         [0, {"Z": 100}, [["Z", 100, 506, 0]]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
