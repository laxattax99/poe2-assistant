"""Offline tests for scripts/trade_link.py. No network access.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import base64
import contextlib
import gzip
import io
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import trade_link  # noqa: E402

AMULET_EXAMPLE = (
    '{"status":{"option":"securable"},"stats":[{"type":"and","filters":'
    '[{"id":"explicit.stat_3489782002","value":{"min":8}}]}],"filters":'
    '{"type_filters":{"filters":{"category":{"option":"accessory.amulet"}}}}}'
)


def decode_link(url: str) -> tuple[str, str]:
    prefix = "https://pathofexile2.com/trade/search/poe2/"
    assert url.startswith(prefix), url
    league, encoded = url[len(prefix):].rsplit("/", 1)
    padded = encoded + "=" * (-len(encoded) % 4)
    return unquote(league), gzip.decompress(base64.urlsafe_b64decode(padded)).decode("utf-8")


class LinkTests(unittest.TestCase):
    def test_example_query_matches_verified_link_payload(self):
        query, link, warnings = trade_link.plan(
            "Standard", "accessory.amulet", ["# to maximum Energy Shield=8"]
        )
        league, payload = decode_link(link)
        self.assertEqual(league, "Standard")
        self.assertEqual(payload, AMULET_EXAMPLE)
        self.assertEqual(json.loads(payload), query)
        self.assertEqual(warnings, [])

    def test_encoding_is_url_safe_unpadded_gzip(self):
        _, link, _ = trade_link.plan("Standard", "accessory.amulet", ["# to maximum Energy Shield=8"])
        encoded = link.rsplit("/", 1)[1]
        self.assertTrue(encoded.startswith("H4sI"))
        self.assertNotIn("=", encoded)
        self.assertNotIn("+", encoded)
        self.assertNotIn("/", encoded)

    def test_league_with_spaces_is_percent_encoded(self):
        _, link, _ = trade_link.plan("Conquerors of Wraeclast", "jewel", [])
        self.assertIn("/search/poe2/Conquerors%20of%20Wraeclast/", link)
        league, _ = decode_link(link)
        self.assertEqual(league, "Conquerors of Wraeclast")

    def test_stat_text_is_matched_loosely(self):
        for spec in ("# to maximum Energy Shield=8", "+# to maximum Energy Shield=8", "to maximum energy shield=8"):
            query, _, _ = trade_link.plan("Standard", "accessory.amulet", [spec])
            self.assertEqual(query["stats"][0]["filters"][0]["id"], "explicit.stat_3489782002", spec)

    def test_minimum_split_at_last_equals_and_keeps_decimals(self):
        self.assertEqual(trade_link.parse_stat_spec("# to Fire Resistance=12.5"), ("# to Fire Resistance", 12.5))
        self.assertEqual(trade_link.parse_stat_spec("# to Fire Resistance=30"), ("# to Fire Resistance", 30))

    def test_unknown_stat_is_an_error(self):
        with self.assertRaises(trade_link.LinkError) as ctx:
            trade_link.plan("Standard", "accessory.amulet", ["# to not a real stat=5"])
        self.assertIn("unknown stat", str(ctx.exception))

    def test_bad_minimum_is_an_error(self):
        with self.assertRaises(trade_link.LinkError):
            trade_link.plan("Standard", "accessory.amulet", ["# to maximum Energy Shield=lots"])
        with self.assertRaises(trade_link.LinkError):
            trade_link.plan("Standard", "accessory.amulet", ["# to maximum Energy Shield"])

    def test_price_filter_is_added_with_currency(self):
        query, link, _ = trade_link.plan("Standard", "jewel", [], max_price=50, currency="exalted")
        self.assertEqual(
            query["filters"]["trade_filters"],
            {"filters": {"price": {"option": "exalted", "max": 50}}},
        )
        _, payload = decode_link(link)
        self.assertEqual(json.loads(payload), query)

    def test_float_price_is_written_as_integer_when_whole(self):
        query, _, _ = trade_link.plan("Standard", "jewel", [], max_price=50.0, currency="chaos")
        self.assertEqual(query["filters"]["trade_filters"]["filters"]["price"]["max"], 50)

    def test_price_needs_currency_and_currency_must_be_known(self):
        with self.assertRaises(trade_link.LinkError):
            trade_link.plan("Standard", "jewel", [], max_price=50)
        with self.assertRaises(trade_link.LinkError):
            trade_link.plan("Standard", "jewel", [], currency="exalted")
        with self.assertRaises(trade_link.LinkError):
            trade_link.plan("Standard", "jewel", [], max_price=5, currency="mirror")

    def test_cli_prints_one_url(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = trade_link.main(["--league", "Standard", "--category", "accessory.amulet",
                                    "--stat", "# to maximum Energy Shield=8"])
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(decode_link(lines[0])[1], AMULET_EXAMPLE)

    def test_cli_unknown_stat_exits_non_zero_with_stderr(self):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = trade_link.main(["--league", "Standard", "--category", "jewel", "--stat", "nope=1"])
        self.assertNotEqual(code, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("unknown stat", err.getvalue())

    def test_max_level_adds_req_filters_lvl_max(self):
        query, link, _ = trade_link.plan("Standard", "accessory.amulet", [], max_level=38)
        self.assertEqual(query["filters"]["req_filters"], {"filters": {"lvl": {"max": 38}}})
        self.assertEqual(json.loads(decode_link(link)[1])["filters"]["req_filters"]["filters"]["lvl"], {"max": 38})

    def test_no_max_level_means_no_level_filter(self):
        query, link, _ = trade_link.plan("Standard", "accessory.amulet", [])
        self.assertNotIn("req_filters", query["filters"])
        self.assertNotIn("req_filters", decode_link(link)[1])

    def test_max_level_keeps_price_filter_too(self):
        query, _, _ = trade_link.plan("Standard", "jewel", [], max_price=20, currency="exalted", max_level=59)
        self.assertEqual(query["filters"]["req_filters"]["filters"]["lvl"]["max"], 59)
        self.assertEqual(query["filters"]["trade_filters"]["filters"]["price"]["max"], 20)

    def test_max_level_must_be_a_whole_number_in_range(self):
        for bad in (0, -5, 101, 38.5, "38", True):
            with self.subTest(bad=bad), self.assertRaises(trade_link.LinkError):
                trade_link.plan("Standard", "accessory.amulet", [], max_level=bad)

    def test_cli_max_level_flag(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = trade_link.main(["--league", "Standard", "--category", "accessory.amulet", "--max-level", "38"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(decode_link(out.getvalue().strip())[1])["filters"]["req_filters"],
                         {"filters": {"lvl": {"max": 38}}})

    def test_stat_data_has_only_explicit_ids_and_license_notice(self):
        data = trade_link.load_data()
        self.assertTrue(data["stats"])
        for row in data["stats"]:
            self.assertTrue(row["id"].startswith("explicit."), row)
            self.assertEqual(set(row), {"text", "id"})
        notice = (Path(__file__).resolve().parents[1] / "scripts" / "data" / "NOTICE-exiled-exchange-2.txt")
        self.assertIn("MIT License", notice.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
