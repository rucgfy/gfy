import unittest
from ledger import replay

class Public(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(replay(100, []), [])

    def test_buy(self):
        self.assertEqual(replay(100500, [[1,"1","ABC","B",100,1000]]),
                         [["OK",0,100,0,500,0]])

    def test_cash(self):
        self.assertEqual(replay(100499, [[1,"1","A","B",100,1000]]),
                         [["CASH",100499,0,0,0,0]])

    def test_unlock(self):
        orders = [[1,"a","X","B",100,1000],[1,"b","X","S",100,1000],
                  [2,"c","X","S",100,1010]]
        self.assertEqual(replay(110000, orders), [
            ["OK",9500,100,0,500,0], ["T1",9500,100,0,0,0],
            ["OK",109949,0,0,500,51]])

    def test_duplicate(self):
        orders = [[1,"a","X","B",100,20],[1,"a","X","B",100,20]]
        self.assertEqual(replay(3000,orders)[-1], ["DUP",500,100,0,0,0])

    def test_large_commission(self):
        self.assertEqual(replay(3000000,[[1,"a","X","B",2000,1000]]),
                         [["OK",999400,2000,0,600,0]])

    def test_bad_qty(self):
        with self.assertRaises(ValueError):
            replay(0,[[1,"a","X","B",1,10]])

    def test_bad_day(self):
        with self.assertRaises(ValueError):
            replay(0,[[2,"a","X","B",100,10],[1,"b","X","S",100,20]])
