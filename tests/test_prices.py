"""Tests for scripts/prices.py. Offline: a fake fetch and invented sample data.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("prices", ROOT / "scripts" / "prices.py")
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

LEAGUE = "Test League"
T0 = 1_800_000_000.0


def exchange_doc(rates=None, primary="divine"):
    return {
        "core": {"items": [], "rates": rates or {"exalted": 300.0, "chaos": 10.0}, "primary": primary, "secondary": "chaos"},
        "items": [
            {"id": "exalted", "name": "Exalted Orb"},
            {"id": "chaos", "name": "Chaos Orb"},
        ],
        "lines": [
            {"id": "exalted", "primaryValue": 0.0033, "volumePrimaryValue": 500.0,
             "maxVolumeCurrency": "divine", "maxVolumeRate": 300.0,
             "sparkline": {"totalChange": -10.0, "data": [0, -10.0]}},
            {"id": "chaos", "primaryValue": 0.1, "volumePrimaryValue": 0.2,
             "maxVolumeCurrency": "chaos", "maxVolumeRate": 10.0,
             "sparkline": {"totalChange": None, "data": []}},
        ],
    }


def stash_doc():
    return {
        "core": {"items": [], "rates": {"exalted": 300.0, "chaos": 10.0}, "primary": "divine", "secondary": "chaos"},
        "lines": [
            {"id": 1, "name": "Runeseeker's Call", "baseType": "Runic Fork", "primaryValue": 2.0,
             "listingCount": 60, "sparkLine": {"totalChange": 4.5, "data": [0, 4.5]}},
            {"id": 2, "name": "Twisted Empyrean", "baseType": "Aberrant Sledge", "primaryValue": 0.5,
             "listingCount": 4, "sparkLine": {"totalChange": -1.0, "data": [0, -1.0]}},
        ],
    }


class FakeFetch:
    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        answer = self.answers[url.split("type=")[-1].split("&")[0]] if "type=" in url else self.answers["index"]
        if isinstance(answer, Exception):
            raise answer
        return answer


def index_doc(names=(LEAGUE,)):
    return {"economyLeagues": [{"name": n, "indexed": True} for n in names], "oldEconomyLeagues": []}


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now


class PricesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cache = self.tmp / "cache"
        self.clock = Clock()
        self.answers = {"index": index_doc(), "Currency": exchange_doc(), "Runes": exchange_doc(),
                        "UniqueWeapons": stash_doc()}
        self.fetch = FakeFetch(self.answers)
        self.client = pr.Client(self.cache, fetch=self.fetch, now=self.clock, sleep=lambda s: None, delay=0)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_exchange_values_convert_from_divine(self):
        rec = self.client.category(LEAGUE, "Currency")
        exalted = next(r for r in rec["rows"] if r["name"] == "Exalted Orb")
        values = pr.row_values(exalted, rec["core"])
        self.assertAlmostEqual(values["divine"], 0.0033)
        self.assertAlmostEqual(values["exalted"], 0.0033 * 300.0)
        self.assertAlmostEqual(values["chaos"], 0.0033 * 10.0)

    def test_stash_rows_keep_listings_and_base(self):
        rec = self.client.category(LEAGUE, "UniqueWeapons")
        row = rec["rows"][0]
        self.assertEqual((row["name"], row["base"], row["listings"]), ("Runeseeker's Call", "Runic Fork", 60))
        self.assertEqual(row["change_7d"], 4.5)

    def test_shape_change_fails_clearly(self):
        self.answers["Currency"] = exchange_doc(primary="chaos")
        with self.assertRaises(pr.ShapeError) as ctx:
            self.client.category(LEAGUE, "Currency")
        self.assertIn("primary currency", str(ctx.exception))

    def test_missing_name_for_id_is_a_shape_error(self):
        doc = exchange_doc()
        doc["items"] = []
        self.answers["Currency"] = doc
        with self.assertRaises(pr.ShapeError):
            self.client.category(LEAGUE, "Currency")

    def test_empty_answer_is_no_data_not_shape(self):
        self.answers["Currency"] = {"core": {"items": [], "rates": {}, "primary": "chaos"}, "lines": [], "items": []}
        with self.assertRaises(pr.PricesError) as ctx:
            self.client.category(LEAGUE, "Currency")
        self.assertIn("no data", str(ctx.exception))
        self.assertNotIsInstance(ctx.exception, pr.ShapeError)

    def test_cache_reused_within_an_hour_then_refetched(self):
        self.client.category(LEAGUE, "Currency")
        self.clock.now = T0 + 3599
        rec = self.client.category(LEAGUE, "Currency")
        self.assertEqual(rec["source"], "cache")
        self.assertEqual(len([c for c in self.fetch.calls if "Currency" in c]), 1)
        self.clock.now = T0 + 3600
        rec = self.client.category(LEAGUE, "Currency")
        self.assertEqual(rec["source"], "fresh")
        self.assertEqual(len([c for c in self.fetch.calls if "Currency" in c]), 2)

    def test_failed_fetch_falls_back_to_cache_with_stale_flag(self):
        self.client.category(LEAGUE, "Currency")
        self.clock.now = T0 + 7200
        self.answers["Currency"] = pr.PricesError("cannot reach poe.ninja")
        rec = self.client.category(LEAGUE, "Currency")
        self.assertEqual(rec["source"], "stale")
        self.assertIn("cannot reach", rec["fetch_error"])

    def test_failed_fetch_without_cache_raises(self):
        self.answers["Currency"] = pr.PricesError("cannot reach poe.ninja")
        with self.assertRaises(pr.PricesError):
            self.client.category(LEAGUE, "Currency")

    def test_unknown_category_is_refused_before_fetch(self):
        with self.assertRaises(pr.PricesError):
            self.client.category(LEAGUE, "Omens")
        self.assertEqual(self.fetch.calls, [])

    def test_thin_rule(self):
        stash_rows = pr.normalize("UniqueWeapons", stash_doc())["rows"]
        self.assertIsNone(pr.thin_reason(stash_rows[0]))
        self.assertIn("fewer than", pr.thin_reason(stash_rows[1]))
        ex = pr.normalize("Currency", exchange_doc())["rows"]
        self.assertIsNone(pr.thin_reason(ex[0]))
        self.assertIsNotNone(ex[0]["volume_ratio"])
        # Ratio rule: an item under 1% of the category median volume is thin.
        tiny = pr.normalize("Currency", exchange_doc())["rows"][0]
        tiny["volume_ratio"] = 0.005
        self.assertIn("under 1%", pr.thin_reason(tiny))

    def test_age_text_and_stale_warning(self):
        self.assertEqual(pr.describe_age(30), "under 1 min")
        self.assertEqual(pr.describe_age(600), "10 min")
        self.assertEqual(pr.describe_age(7200), "2 h")
        self.assertEqual(pr.describe_age(86400), "1 day")
        self.assertEqual(pr.describe_age(3 * 86400), "3 days")
        rec = self.client.category(LEAGUE, "Currency")
        rec["source"] = "stale"
        rec["fetch_error"] = "x"
        self.clock.now = T0 + 2 * 86400
        self.assertTrue(any("WARNING" in line for line in pr.header_lines(rec, self.clock.now)))
        self.assertTrue(pr.row_record(rec["rows"][0], rec, self.clock.now)["stale_warning"])

    def test_match_exact_then_substring(self):
        rows = pr.normalize("UniqueWeapons", stash_doc())["rows"]
        self.assertEqual(len(pr.match_rows(rows, "runeseeker's call")), 1)
        self.assertEqual(len(pr.match_rows(rows, "Runeseeker's Call Runic Fork")), 1)
        self.assertEqual(pr.match_rows(rows, "nothing like this"), [])

    def test_league_from_character_file(self):
        local = self.tmp / "local"
        (local / "characters").mkdir(parents=True)
        (local / "characters" / "ACTIVE.md").write_text("active: mine\n")
        (local / "characters" / "mine.md").write_text("---\nleague: Test League  # set by player\n---\n")
        self.assertEqual(pr.character_league(local), "Test League")
        self.assertEqual(pr.resolve_league(None, local, self.client), LEAGUE)

    def test_missing_league_asks_once_and_stops(self):
        local = self.tmp / "local"
        (local / "characters").mkdir(parents=True)
        (local / "characters" / "ACTIVE.md").write_text("active: none\n")
        with self.assertRaises(pr.LeagueError) as ctx:
            pr.resolve_league(None, local, self.client)
        self.assertIn("Ask the player once", str(ctx.exception))

    def test_unknown_league_is_refused(self):
        with self.assertRaises(pr.LeagueError):
            pr.resolve_league("Not A League", self.tmp / "local", self.client)

    def test_unknown_league_detected_from_index(self):
        league_check = pr.Client(self.cache, fetch=self.fetch, now=self.clock, sleep=lambda s: None, delay=0)
        self.assertEqual(pr.resolve_league(LEAGUE.lower(), self.tmp / "local", league_check), LEAGUE)

    def test_run_price_json_and_not_found(self):
        out = io.StringIO()
        err = io.StringIO()
        code = pr.run(["price", "Exalted Orb", "Nothing Here", "--league", LEAGUE, "--category", "Currency", "--json"],
                      client=self.client, local_dir=self.tmp / "local", out=out, err=err)
        self.assertEqual(code, 1)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload[0]["query"], "Exalted Orb")
        self.assertEqual(payload[0]["matches"][0]["source"], "fresh")
        self.assertEqual(payload[1]["matches"], [])

    def test_run_price_text_prints_low_confidence_and_no_estimate(self):
        out = io.StringIO()
        code = pr.run(["price", "Twisted Empyrean", "--league", LEAGUE, "--category", "UniqueWeapons"],
                      client=self.client, local_dir=self.tmp / "local", out=out, err=io.StringIO())
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("Low confidence: fewer than", text)
        self.assertIn("Age:", text)

    def test_status_lists_cache_ages(self):
        self.client.category(LEAGUE, "Currency")
        out = io.StringIO()
        pr.run(["status"], client=self.client, local_dir=self.tmp / "local", out=out, err=io.StringIO())
        self.assertIn("age under 1 min", out.getvalue())


if __name__ == "__main__":
    unittest.main()
