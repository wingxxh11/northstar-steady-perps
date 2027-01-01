import unittest
from strategy import *

class TestStrategy(unittest.TestCase):
    def test_order_tag_valid(self):
        self.assertEqual(order_tag("abcdef12", 1), "mf1.abcdef12.1")
    def test_order_tag_invalid_commit(self):
        with self.assertRaises(ValueError):
            order_tag("ABCDEF12", 1)
        with self.assertRaises(ValueError):
            order_tag("short", 1)
    def test_order_tag_invalid_n(self):
        with self.assertRaises(ValueError):
            order_tag("abcdef12", 0)
        with self.assertRaises(ValueError):
            order_tag("abcdef12", True)
    def test_mppm_zero(self):
        self.assertEqual(mppm([]), 0.0)
        self.assertEqual(mppm([0,0,0]), 0.0)
    def test_mppm_positive(self):
        self.assertGreater(mppm([0.01,0.02,0.03]), 0)
    def test_momentum_short(self):
        self.assertEqual(momentum([1,2,3]), 0.0)
    def test_target_notionals_cap(self):
        m = {s: 1.0 for s in SLUGS}
        t = target_notionals(10000, m)
        for v in t.values():
            self.assertLessEqual(abs(v), 0.20*10000 + 1e-9)
    def test_target_notionals_drop_small(self):
        m = {"btc": 0.001}
        t = target_notionals(1000, m)
        self.assertEqual(t, {})
    def test_should_flatten(self):
        self.assertTrue(should_flatten(98.7, 100))
        self.assertFalse(should_flatten(99, 100))
    def test_flatten_orders(self):
        pos = [{"slug":"btc","qty":5},{"slug":"eth","qty":-2}]
        o = flatten_orders(pos)
        self.assertEqual(len(o), 2)
        self.assertEqual(o[0]["side"], "sell")
        self.assertEqual(o[1]["side"], "buy")
    def test_rebalance(self):
        cur = {"btc": 1000}
        tgt = {"btc": 2000, "eth": 500}
        o = rebalance_orders(cur, tgt)
        self.assertTrue(any(x["slug"]=="btc" and x["side"]=="buy" for x in o))
        self.assertTrue(any(x["slug"]=="eth" for x in o))

if __name__ == "__main__":
    unittest.main()
