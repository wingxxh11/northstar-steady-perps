import unittest
import io, contextlib
from unittest import mock
from strategy import *
import bot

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

class TestBotTransport(unittest.TestCase):
    def _ok_proc(self, body='{"equity":1}', code=200):
        p = mock.Mock()
        p.returncode = 0
        p.stdout = (body + "\n" + str(code)).encode()
        p.stderr = b""
        return p

    def test_curl_get_uses_curl_and_returns_payload(self):
        calls = []
        def fake_run(args, **kw):
            calls.append(args)
            self.assertIn("-sS", args)
            self.assertIn("Authorization: Bearer secret-key", args)
            self.assertIn("https://api.predicted.gg/v1/account", args)
            self.assertIn("-w", args)
            self.assertEqual(kw.get("input"), None)
            return self._ok_proc()
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", side_effect=fake_run):
            status, data = bot.api("GET", "/v1/account", "secret-key")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"equity": 1})
        self.assertEqual(len(calls), 1)

    def test_curl_post_sends_body_via_stdin(self):
        seen = {}
        def fake_run(args, **kw):
            seen["args"] = args
            seen["input"] = kw.get("input")
            return self._ok_proc('{"ok":true}', 201)
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", side_effect=fake_run):
            status, data = bot.api("POST", "/v1/orders", "secret-key", {"x": 1})
        self.assertEqual(status, 201)
        self.assertEqual(data, {"ok": True})
        self.assertIn("--data-binary", seen["args"])
        self.assertIn("@-", seen["args"])
        self.assertIn("Content-Type: application/json", seen["args"])
        self.assertEqual(seen["input"], b'{"x": 1}')

    def test_get_retries_up_to_four_times(self):
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", return_value=self._ok_proc("", 500)) as m:
            status, data = bot.api("GET", "/v1/positions", "secret-key")
        self.assertEqual(m.call_count, 4)
        self.assertEqual((status, data), (0, None))

    def test_get_recovers_on_retry(self):
        responses = [self._ok_proc("", 500), self._ok_proc('[{"slug":"btc"}]', 200)]
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", side_effect=responses) as m:
            status, data = bot.api("GET", "/v1/positions", "secret-key")
        self.assertEqual(m.call_count, 2)
        self.assertEqual(status, 200)
        self.assertEqual(data, [{"slug": "btc"}])

    def test_post_never_retried(self):
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", return_value=self._ok_proc("", 500)) as m:
            status, data = bot.api("POST", "/v1/orders", "secret-key", {"x": 1})
        self.assertEqual(m.call_count, 1)
        self.assertEqual(status, 500)

    def test_urllib_fallback_when_curl_missing(self):
        with mock.patch.object(bot, "_curl_available", return_value=False), \
             mock.patch.object(bot, "_urllib_request", return_value=(200, {"a": 1})) as u, \
             mock.patch.object(bot.subprocess, "run") as sr:
            status, data = bot.api("GET", "/v1/account", "secret-key")
        self.assertEqual(sr.call_count, 0)
        self.assertEqual(u.call_count, 1)
        self.assertEqual((status, data), (200, {"a": 1}))

    def test_curl_missing_binary_falls_back(self):
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", side_effect=OSError("no curl")), \
             mock.patch.object(bot, "_urllib_request", return_value=(200, {"a": 2})) as u:
            status, data = bot.api("GET", "/v1/account", "secret-key")
        self.assertEqual(u.call_count, 1)
        self.assertEqual((status, data), (200, {"a": 2}))

    def test_key_never_printed(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(bot, "_curl_available", return_value=True), \
             mock.patch.object(bot.subprocess, "run", return_value=self._ok_proc()):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                bot.api("GET", "/v1/account", "super-secret-key")
        self.assertNotIn("super-secret-key", out.getvalue())
        self.assertNotIn("super-secret-key", err.getvalue())

    def test_price_path_has_7d_window(self):
        self.assertEqual(
            bot.price_path("btc"),
            "/v1/assets/crypto/btc/prices?window=7d",
        )
        self.assertTrue(bot.price_path("eth").endswith("?window=7d"))

    def test_parse_equity_returns_floats(self):
        equity, day_open = bot._parse_equity({"equity": "123.45"}, {})
        self.assertIsInstance(equity, float)
        self.assertIsInstance(day_open, float)
        self.assertEqual(equity, 123.45)
        self.assertEqual(day_open, 123.45)

    def test_parse_equity_day_open_from_state(self):
        equity, day_open = bot._parse_equity(
            {"equity": 100}, {"day_open_equity": "110.5"})
        self.assertEqual(equity, 100.0)
        self.assertEqual(day_open, 110.5)
        self.assertIsInstance(day_open, float)

    def test_parse_equity_fetch_failure_falls_back_to_state(self):
        equity, day_open = bot._parse_equity(None, {"day_open_equity": "99.9"})
        self.assertEqual(equity, 99.9)
        self.assertEqual(day_open, 99.9)


if __name__ == "__main__":
    unittest.main()
