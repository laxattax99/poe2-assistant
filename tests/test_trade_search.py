"""Offline tests for scripts/trade_search.py. Fake transports only: no network access.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import trade_search  # noqa: E402
from trade_search import Reply  # noqa: E402

ARGV = ["--league", "Standard", "--category", "accessory.amulet", "--stat", "# to maximum Energy Shield=8"]
JSON_HEADERS = {"content-type": "application/json"}


class FakeTransport:
    """Returns scripted replies in order and records every call."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, body=None):
        self.calls.append((url, body))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok_search(ids=("a1", "a2"), total=2, headers=None):
    return Reply(200, {**JSON_HEADERS, **(headers or {})}, json.dumps({"id": "q1", "result": list(ids), "total": total}))


def ok_fetch(prices=(("exalted", 12), ("chaos", 900))):
    result = [{"listing": {"price": {"amount": amount, "currency": cur}}} for cur, amount in prices]
    return Reply(200, JSON_HEADERS, json.dumps({"result": result}))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_means_off(self):
        self.assertFalse(trade_search.auto_search_enabled(self.settings))

    def test_missing_key_or_false_means_off(self):
        self.settings.write_text(json.dumps({"other": True}))
        self.assertFalse(trade_search.auto_search_enabled(self.settings))
        self.settings.write_text(json.dumps({"auto_search": False}))
        self.assertFalse(trade_search.auto_search_enabled(self.settings))

    def test_non_boolean_true_is_not_enough(self):
        self.settings.write_text(json.dumps({"auto_search": "true"}))
        self.assertFalse(trade_search.auto_search_enabled(self.settings))

    def test_bad_json_means_off(self):
        self.settings.write_text("{not json")
        self.assertFalse(trade_search.auto_search_enabled(self.settings))

    def test_off_exits_3_before_any_network_call(self):
        transport = FakeTransport()
        code, payload, message = trade_search.run(ARGV, settings_path=self.settings, transport=transport)
        self.assertEqual(code, 3)
        self.assertIsNone(payload)
        self.assertIn("auto_search is off", message)
        self.assertEqual(transport.calls, [])


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Path(self.tmp.name) / "settings.json"
        self.settings.write_text(json.dumps({"auto_search": True}))
        self.sleeps = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, *replies, argv=ARGV):
        transport = FakeTransport(*replies)
        code, payload, message = trade_search.run(
            argv, settings_path=self.settings, transport=transport, sleep=self.sleeps.append
        )
        return code, payload, message, transport

    def test_one_search_then_one_fetch_returns_listings_and_link(self):
        code, payload, message, transport = self.run_with(ok_search(), ok_fetch())
        self.assertEqual(code, 0)
        self.assertIsNone(message)
        self.assertEqual(payload["listings"], [{"price": 12, "currency": "exalted"}, {"price": 900, "currency": "chaos"}])
        self.assertEqual(payload["total"], 2)
        self.assertTrue(payload["url"].startswith("https://pathofexile2.com/trade/search/poe2/Standard/"))
        self.assertEqual(len(transport.calls), 2)
        search_url, body = transport.calls[0]
        self.assertTrue(search_url.endswith("/search/poe2/Standard"))
        self.assertEqual(body["sort"], {"price": "asc"})
        self.assertEqual(body["query"]["stats"][0]["filters"][0]["id"], "explicit.stat_3489782002")
        fetch_url, _ = transport.calls[1]
        self.assertIn("/fetch/a1,a2?query=q1", fetch_url)

    def test_no_results_skips_fetch(self):
        code, payload, _, transport = self.run_with(ok_search(ids=(), total=0))
        self.assertEqual(code, 0)
        self.assertEqual(payload["listings"], [])
        self.assertEqual(len(transport.calls), 1)

    def test_user_agent_is_honest(self):
        self.assertIn("poe2-assistant", trade_search.USER_AGENT)
        self.assertNotIn("Mozilla", trade_search.USER_AGENT)

    def test_403_stops_without_retry(self):
        code, payload, message, transport = self.run_with(Reply(403, {}, ""), ok_fetch())
        self.assertEqual(code, 1)
        self.assertIn("HTTP 403", message)
        self.assertEqual(len(transport.calls), 1)
        self.assertTrue(payload["url"].startswith("https://pathofexile2.com/"))

    def test_429_stops_without_retry(self):
        code, _, message, transport = self.run_with(Reply(429, {"retry-after": "5"}, ""))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 429", message)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(self.sleeps, [])

    def test_bot_check_page_stops_without_retry(self):
        html = Reply(200, {"content-type": "text/html"}, "<html>Just a moment...</html>")
        code, _, message, transport = self.run_with(html)
        self.assertEqual(code, 1)
        self.assertIn("bot check", message)
        self.assertEqual(len(transport.calls), 1)

    def test_trade_error_body_stops(self):
        err = Reply(200, JSON_HEADERS, json.dumps({"error": {"code": 1, "message": "League not found"}}))
        code, _, message, _ = self.run_with(err)
        self.assertEqual(code, 1)
        self.assertIn("League not found", message)

    def test_network_error_falls_back_to_link(self):
        code, payload, message, transport = self.run_with(urllib.error.URLError("offline"))
        self.assertEqual(code, 1)
        self.assertIn("network error", message)
        self.assertIn("url", payload)
        self.assertEqual(len(transport.calls), 1)

    def test_rate_limit_window_is_waited_before_next_request(self):
        headers = {"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "1:5:0", "x-rate-limit-ip-state": "1:5:0"}
        code, payload, _, transport = self.run_with(ok_search(headers=headers), ok_fetch())
        self.assertEqual(code, 0)
        self.assertEqual(self.sleeps, [5])
        self.assertEqual(len(transport.calls), 2)

    def test_long_rate_limit_window_stops_instead_of_waiting(self):
        headers = {"x-rate-limit-rules": "Ip", "x-rate-limit-ip": "1:300:0", "x-rate-limit-ip-state": "1:300:0"}
        code, _, message, transport = self.run_with(ok_search(headers=headers), ok_fetch())
        self.assertEqual(code, 1)
        self.assertIn("rate limit", message)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(self.sleeps, [])

    def test_max_level_is_sent_in_the_search_query(self):
        code, _, _, transport = self.run_with(ok_search(), ok_fetch(), argv=ARGV + ["--max-level", "38"])
        self.assertEqual(code, 0)
        self.assertEqual(transport.calls[0][1]["query"]["filters"]["req_filters"], {"filters": {"lvl": {"max": 38}}})

    def test_unknown_stat_exits_2_without_network(self):
        code, _, message, transport = self.run_with(argv=["--league", "Standard", "--category", "jewel", "--stat", "nope=1"])
        self.assertEqual(code, 2)
        self.assertIn("unknown stat", message)
        self.assertEqual(transport.calls, [])

    def test_parse_limits_reads_each_window(self):
        headers = {
            "x-rate-limit-rules": "Ip,Account",
            "x-rate-limit-ip": "45:60:60,90:120:60",
            "x-rate-limit-ip-state": "3:60:0,4:120:0",
            "x-rate-limit-account": "10:10:0",
            "x-rate-limit-account-state": "2:10:0",
        }
        self.assertEqual(trade_search.parse_limits(headers), [[45, 60, 3], [90, 120, 4], [10, 10, 2]])


if __name__ == "__main__":
    unittest.main()
