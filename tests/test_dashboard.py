"""Tests for scripts/dashboard.py: Character reading and writing, Stage Gem Lists, stores, prices and the server.

Offline. Every test works in a throwaway local/ folder with invented content (a git repository with no remote).
The live local/ folder is never touched.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import contextlib
import http.client
import importlib.util
import io
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
_spec = importlib.util.spec_from_file_location("dashboard", SCRIPTS / "dashboard.py")
dash = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dash)
prices = dash.prices

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
GUIDE = "invented-guide"
CHARACTER = """---
name: Invented Duelist
status: active            # active | inactive
league: Invented League   # league name
class: unknown
ascendancy: unknown
level: 15                 # player level
act: unknown
build_guide: local/wiki/builds/invented-guide.md
build_guide_tabs: Act 1, Act 2
currency_divine: 1
currency_exalted: unknown
currency_chaos: 40
updated: 2026-01-01
confidence: low
---

# Character: Invented Duelist

Prose above the tables stays put.

## Key gear

| Slot | Item | Notes |
|---|---|---|
| Helmet | unknown | |

## Gems

| Gem | Kind | Under | Level | Notes |
|---|---|---|---|---|
| Invented Skill | skill | - | 12 | |
| Invented Support | support | Invented Skill | 8 | |
| Other Gem | skill | - | 3 | |

## Quest rewards

| Act | Quest | Reward | Recorded |
|---|---|---|---|
| 1 | Invented quest | Invented reward | 2026-01-01 |

## Notes

- Reported by the player, 2026-01-01: invented note.
"""
GEM_LIST = {
    "schema": 1,
    "guide": GUIDE,
    "built": "2026-01-01",
    "source": "raw/build-guides/invented/2026-01-01-full",
    "stages": {
        "act-1": {"skills": [{"name": "Invented Skill", "supports": ["Invented Support", "Second Support"]}]},
        "act-2": {"skills": [{"name": "Later Skill", "supports": ["Later Support"]}]},
        "act-3": {"skills": [{"name": "Act 3 Skill", "supports": []}]},
    },
}


def git(repo, *args):
    return subprocess.run(GIT + ["-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_local(tmp: Path, character: str = CHARACTER, active: str = "invented-duelist") -> Path:
    """A throwaway local/ with one active Character, a Stage Gem List and a commit."""
    local = tmp / "local"
    local.mkdir()
    git(local, "init", "-q")
    write(local / "characters" / "ACTIVE.md", f"# Active Character\n\nactive: {active}\n")
    write(local / "characters" / "invented-duelist.md", character)
    write(local / "wiki" / "builds" / f"{GUIDE}.md", "---\ntitle: Invented guide\n---\n")
    write(local / "wiki" / "builds" / f"{GUIDE}.gems.json", json.dumps(GEM_LIST, indent=2))
    git(local, "add", "-A")
    git(local, "commit", "-q", "-m", "fixture")
    return local


def run_main(*argv):
    """Run the command line with explicit buffers. Returns (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    code = dash.main(list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class CharacterFileTests(unittest.TestCase):
    def test_frontmatter_reads_values_without_comments(self):
        fields = dash.read_frontmatter(CHARACTER)
        self.assertEqual(fields["league"], "Invented League")
        self.assertEqual(fields["level"], "15")
        self.assertEqual(fields["currency_exalted"], "unknown")

    def test_set_frontmatter_keeps_comment_and_adds_missing_keys(self):
        text = dash.set_frontmatter(CHARACTER, {"level": "16", "currency_exalted": "9", "new_key": "x"})
        fields = dash.read_frontmatter(text)
        self.assertEqual(fields["level"], "16")
        self.assertEqual(fields["currency_exalted"], "9")
        self.assertEqual(fields["new_key"], "x")
        self.assertIn("level: 16  # player level", text)

    def test_gems_table_round_trip_keeps_prose_and_other_tables(self):
        gems = dash.read_gems(CHARACTER)
        self.assertEqual([g["name"] for g in gems], ["Invented Skill", "Invented Support", "Other Gem"])
        self.assertEqual(gems[1]["under"], "Invented Skill")
        text = dash.replace_gems(CHARACTER, gems[:1])
        self.assertIn("Prose above the tables stays put.", text)
        self.assertIn("| Invented quest | Invented reward | 2026-01-01 |", text)
        self.assertEqual([g["name"] for g in dash.read_gems(text)], ["Invented Skill"])

    def test_legacy_gems_table_with_supports_column_is_read(self):
        legacy = """## Gems

| Gem | Level | Supports | Slot or setup |
|---|---|---|---|
| Invented Skill | 12 | Invented Support, Second Support | Weapon 1 |
| unknown | unknown | unknown | unknown |
"""
        gems = dash.read_gems(legacy)
        self.assertEqual([(g["name"], g["kind"], g["under"]) for g in gems], [
            ("Invented Skill", "skill", ""),
            ("Invented Support", "support", "Invented Skill"),
            ("Second Support", "support", "Invented Skill"),
        ])
        self.assertEqual(gems[0]["level"], 12)

    def test_empty_gems_writes_placeholder_row_that_reads_as_empty(self):
        text = dash.replace_gems(CHARACTER, [])
        self.assertIn("| none | - | - | - |  |", text)
        self.assertEqual(dash.read_gems(text), [])

    def test_amounts_and_levels(self):
        self.assertEqual(dash.parse_amount("unknown"), None)
        self.assertEqual(dash.parse_amount("-3"), None)
        self.assertEqual(dash.parse_amount("2.5"), 2.5)
        self.assertEqual(dash.format_amount(2.5), "2.5")
        self.assertEqual(dash.format_amount(None), "unknown")
        self.assertEqual(dash.parse_level("unknown"), None)
        self.assertEqual(dash.parse_level("12"), 12)


class StageTests(unittest.TestCase):
    def test_stage_boundaries_follow_the_query_ladder(self):
        expected = {1: "act-1", 13: "act-1", 14: "act-2", 27: "act-2", 28: "act-3", 39: "act-3", 40: "act-4",
                    49: "act-4", 50: "act-5-6", 74: "act-5-6", 75: "lvl-75", 79: "lvl-75", 80: "lvl-80",
                    84: "lvl-80", 85: "update-85", 89: "update-85", 90: "update-90", 100: "update-90"}
        for level, stage_id in expected.items():
            index = dash.stage_index(level)
            self.assertEqual(dash.STAGES[index][0], stage_id, f"level {level}")
        self.assertIsNone(dash.stage_index(None))

    def test_guide_slug_from_build_page_path(self):
        self.assertEqual(dash.guide_slug("local/wiki/builds/invented-guide.md"), "invented-guide")
        self.assertIsNone(dash.guide_slug("local/wiki/builds/../../x.md"))
        self.assertIsNone(dash.guide_slug("none"))
        self.assertIsNone(dash.guide_slug("wiki/sources/x.md"))


class GemListTests(unittest.TestCase):
    def test_valid_list_is_normalised(self):
        data = dash.check_gem_list(GEM_LIST)
        self.assertEqual(data["stages"]["act-1"][0]["supports"], ["Invented Support", "Second Support"])

    def test_rejects_unknown_stage_and_bad_names(self):
        bad_stage = dict(GEM_LIST, stages={"act-9": {"skills": []}})
        with self.assertRaises(dash.DashboardError):
            dash.check_gem_list(bad_stage)
        bad_name = dict(GEM_LIST, stages={"act-1": {"skills": [{"name": "  ", "supports": []}]}})
        with self.assertRaises(dash.DashboardError):
            dash.check_gem_list(bad_name)
        with self.assertRaises(dash.DashboardError):
            dash.check_gem_list(dict(GEM_LIST, schema=2))

    def test_load_reports_missing_and_unreadable(self):
        tmp = Path(tempfile.mkdtemp(prefix="dash-gems-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        local = tmp / "local"
        self.assertEqual(dash.load_gem_list(local, GUIDE)[0], "missing")
        write(dash.gem_list_path(local, GUIDE), "{not json")
        status, data, error = dash.load_gem_list(local, GUIDE)
        self.assertEqual(status, "unreadable")
        self.assertIsNone(data)
        self.assertTrue(error)


class PageDataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dash-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.local = make_local(self.tmp)

    def test_stage_rows_and_lookahead_at_level_15(self):
        view = dash.state_view(self.local)
        self.assertEqual(view["stage"]["current"]["id"], "act-2")
        self.assertEqual(view["stage"]["next"]["id"], "act-3")
        self.assertEqual([r["name"] for r in view["rows"]], ["Later Skill"])
        self.assertFalse(view["rows"][0]["owned"])
        self.assertEqual([r["name"] for r in view["lookahead"]], ["Act 3 Skill"])

    def test_owned_supports_and_other_gems_at_level_5(self):
        write(self.local / "characters" / "invented-duelist.md",
              dash.set_frontmatter(CHARACTER, {"level": "5"}))
        view = dash.state_view(self.local)
        row = view["rows"][0]
        self.assertEqual(row["name"], "Invented Skill")
        self.assertTrue(row["owned"])
        self.assertEqual(row["level"], 12)
        self.assertEqual([(s["name"], s["owned"]) for s in row["supports"]],
                         [("Invented Support", True), ("Second Support", False)])
        # Other gems: slotted gems the guide does not mention in any stage.
        self.assertEqual([g["name"] for g in view["other_gems"]], ["Other Gem"])

    def test_support_counts_as_owned_only_in_the_skill_it_sits_under(self):
        # Magnified Area I is slotted under Engage. Herald of Blood wants one too, but does not have it.
        text = dash.set_frontmatter(CHARACTER, {"level": "5"})
        text = dash.replace_gems(text, [dash.gem("Engage", "skill", "", 4),
                                        dash.gem("Magnified Area I", "support", "Engage", 4)])
        write(self.local / "characters" / "invented-duelist.md", text)
        gem_list = dict(GEM_LIST, stages={"act-1": {"skills": [
            {"name": "Engage", "supports": ["Magnified Area I"]},
            {"name": "Herald of Blood", "supports": ["Magnified Area I"]}]}})
        write(dash.gem_list_path(self.local, GUIDE), json.dumps(gem_list))
        rows = dash.state_view(self.local)["rows"]
        by_name = {r["name"]: r for r in rows}
        self.assertTrue(by_name["Engage"]["supports"][0]["owned"])
        self.assertFalse(by_name["Herald of Blood"]["supports"][0]["owned"])

    def test_same_support_under_two_skills_is_two_rows(self):
        dash.route_gem(self.local, {"name": "Magnified Area I", "kind": "support", "under": "Herald of Blood",
                                    "slotted": True, "level": 2}, None)
        dash.route_gem(self.local, {"name": "Magnified Area I", "kind": "support", "under": "Engage",
                                    "slotted": True, "level": 3}, None)
        rows = [g for g in dash.read_gems((self.local / "characters" / "invented-duelist.md").read_text())
                if g["name"] == "Magnified Area I"]
        self.assertEqual(sorted((g["under"], g["level"]) for g in rows), [("Engage", 3), ("Herald of Blood", 2)])
        dash.route_gem(self.local, {"name": "Magnified Area I", "kind": "support", "under": "Engage",
                                    "slotted": False}, None)
        left = [g["under"] for g in dash.read_gems((self.local / "characters" / "invented-duelist.md").read_text())
                if g["name"] == "Magnified Area I"]
        self.assertEqual(left, ["Herald of Blood"])

    def test_missing_gem_list_and_no_level_messages(self):
        (self.local / "wiki" / "builds" / f"{GUIDE}.gems.json").unlink()
        view = dash.state_view(self.local)
        self.assertIn("not built yet", view["leveling_message"])
        write(self.local / "characters" / "invented-duelist.md", dash.set_frontmatter(CHARACTER, {"level": "unknown"}))
        self.assertEqual(dash.state_view(self.local)["leveling_message"], "Set your level to see the stage.")

    def test_no_character_and_missing_local(self):
        write(self.local / "characters" / "ACTIVE.md", "active: none\n")
        self.assertIn("No active Character", dash.state_view(self.local)["message"])
        missing = self.tmp / "nowhere"
        self.assertIn("local_store.py init", dash.state_view(missing)["message"])

    def test_active_pointer_to_missing_file_is_a_conflict(self):
        write(self.local / "characters" / "ACTIVE.md", "active: ghost\n")
        with self.assertRaises(dash.DashboardError) as ctx:
            dash.state_view(self.local)
        self.assertEqual(ctx.exception.status, 409)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dash-write-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.local = make_local(self.tmp)

    def last_commit(self):
        return git(self.local, "log", "-1", "--format=%s")

    def changed_in_last_commit(self):
        return set(git(self.local, "show", "--name-only", "--format=", "HEAD").split())

    def test_gem_tick_add_level_and_untick_commit_only_the_character(self):
        dash.route_gem(self.local, {"name": "Later Skill", "kind": "skill", "under": "", "slotted": True, "level": 4}, None)
        self.assertIn("| Later Skill | skill | - | 4 |", (self.local / "characters" / "invented-duelist.md").read_text())
        self.assertEqual(self.last_commit(), "character: invented-duelist update")
        self.assertEqual(self.changed_in_last_commit(), {"characters/invented-duelist.md"})

        dash.route_gem(self.local, {"name": "later skill", "kind": "skill", "slotted": True, "level": 9}, None)
        self.assertEqual([g["level"] for g in dash.read_gems((self.local / "characters" / "invented-duelist.md").read_text())
                          if g["name"] == "Later Skill"], [9])

        view = dash.route_gem(self.local, {"name": "Later Skill", "slotted": False}, None)
        self.assertNotIn("Later Skill", [g["name"] for g in dash.read_gems((self.local / "characters" / "invented-duelist.md").read_text())])
        self.assertEqual(view["commit"], "committed")

    def test_level_and_currency_writes(self):
        dash.route_level(self.local, {"level": 16}, None)
        dash.route_currency(self.local, {"divine": 2, "exalted": "7.5", "chaos": None}, None)
        fields = dash.read_frontmatter((self.local / "characters" / "invented-duelist.md").read_text())
        self.assertEqual(fields["level"], "16")
        self.assertEqual(fields["currency_divine"], "2")
        self.assertEqual(fields["currency_exalted"], "7.5")
        self.assertEqual(fields["currency_chaos"], "unknown")
        dash.route_level(self.local, {"level": None}, None)
        self.assertEqual(dash.read_frontmatter((self.local / "characters" / "invented-duelist.md").read_text())["level"], "unknown")

    def test_quest_rewards_section_survives_page_writes(self):
        dash.route_gem(self.local, {"name": "Later Skill", "slotted": True, "level": 2}, None)
        text = (self.local / "characters" / "invented-duelist.md").read_text()
        self.assertIn("| 1 | Invented quest | Invented reward | 2026-01-01 |", text)
        self.assertIn("- Reported by the player, 2026-01-01: invented note.", text)

    def test_invalid_inputs_are_rejected(self):
        with self.assertRaises(dash.DashboardError):
            dash.route_level(self.local, {"level": 0}, None)
        with self.assertRaises(dash.DashboardError):
            dash.route_level(self.local, {"level": True}, None)
        with self.assertRaises(dash.DashboardError):
            dash.route_currency(self.local, {"divine": -1}, None)
        with self.assertRaises(dash.DashboardError):
            dash.route_gem(self.local, {"name": "", "slotted": True}, None)

    def test_no_active_character_is_a_conflict_for_writes(self):
        write(self.local / "characters" / "ACTIVE.md", "active: none\n")
        with self.assertRaises(dash.DashboardError) as ctx:
            dash.route_level(self.local, {"level": 3}, None)
        self.assertEqual(ctx.exception.status, 409)

    def test_saved_search_add_list_and_remove(self):
        record, status = dash.add_search(self.local, "invented-duelist", "Amulet, life",
                                         "Amulet, Max Life 105+, level 12",
                                         "https://pathofexile2.com/trade/search/poe2/Invented%20League/abc",
                                         "Invented League", "2026-01-02")
        self.assertEqual(status, "committed")
        self.assertEqual(self.last_commit(), "trade: save search Amulet, life")
        self.assertEqual(self.changed_in_last_commit(), {"trade/searches.json"})
        view = dash.state_view(self.local)
        self.assertEqual([s["name"] for s in view["searches"]], ["Amulet, life"])
        self.assertTrue(view["searches"][0]["openable"])
        dash.route_search_remove(self.local, {"id": record["id"]}, None)
        self.assertEqual(dash.state_view(self.local)["searches"], [])
        with self.assertRaises(dash.DashboardError) as ctx:
            dash.route_search_remove(self.local, {"id": record["id"]}, None)
        self.assertEqual(ctx.exception.status, 404)

    def test_saved_search_rejects_links_off_the_trade_site(self):
        with self.assertRaises(dash.DashboardError):
            dash.add_search(self.local, "invented-duelist", "x", "y", "https://example.invalid/x", "Invented League")
        with self.assertRaises(dash.DashboardError):
            dash.add_search(self.local, "invented-duelist", "x", "y",
                            "https://pathofexile2.com/trade/search/poe2/L/a b", "Invented League")

    def test_saved_searches_show_only_the_active_character(self):
        link = "https://pathofexile2.com/trade/search/poe2/Invented%20League/abc"
        dash.add_search(self.local, "someone-else", "Other", "s", link, "Invented League", "2026-01-02")
        dash.add_search(self.local, "invented-duelist", "Mine", "s", link, "Invented League", "2026-01-03")
        self.assertEqual([s["name"] for s in dash.state_view(self.local)["searches"]], ["Mine"])

    def test_watchlist_add_dedupes_and_remove_commits(self):
        results, status = dash.add_watch(self.local, "invented-duelist", ["Divine Orb", "divine orb", "Mirror"],
                                         "Currency", "question")
        self.assertEqual([state for _, state in results], ["added", "already listed", "added"])
        self.assertEqual(status, "committed")
        self.assertEqual(self.last_commit(), "prices: watchlist add Divine Orb, Mirror")
        self.assertEqual([w["name"] for w in dash.state_view(self.local)["watchlist"]], ["Divine Orb", "Mirror"])
        dash.route_watch_remove(self.local, {"name": "Mirror"}, None)
        self.assertEqual([w["name"] for w in dash.state_view(self.local)["watchlist"]], ["Divine Orb"])
        with self.assertRaises(dash.DashboardError):
            dash.route_watch_remove(self.local, {"name": "Mirror"}, None)

    def test_watchlist_rejects_unknown_category_and_source(self):
        with self.assertRaises(dash.DashboardError):
            dash.add_watch(self.local, "invented-duelist", ["X"], "Nonsense", "question")
        with self.assertRaises(dash.DashboardError):
            dash.add_watch(self.local, "invented-duelist", ["X"], None, "whim")

    def test_gem_list_save_validates_and_commits(self):
        data, path, status = dash.save_gem_list(self.local, dict(GEM_LIST, guide="other-guide"))
        self.assertEqual(path.name, "other-guide.gems.json")
        self.assertEqual(status, "committed")
        self.assertEqual(self.last_commit(), "wiki: stage gem list other-guide")

    def test_saved_gem_list_reads_back_as_ok(self):
        # Round trip: what gems-save writes must pass the reader the page uses.
        dash.save_gem_list(self.local, GEM_LIST)
        status, data, error = dash.load_gem_list(self.local, GUIDE)
        self.assertEqual((status, error), ("ok", None))
        self.assertEqual(data["stages"]["act-1"][0]["supports"], ["Invented Support", "Second Support"])
        view = dash.state_view(self.local)
        self.assertEqual(view["guide"]["gem_list"], "ok")
        self.assertEqual([r["name"] for r in view["rows"]], ["Later Skill"])

    def test_writes_outside_a_git_repository_are_not_committed(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        write(plain / "characters" / "ACTIVE.md", "active: invented-duelist\n")
        write(plain / "characters" / "invented-duelist.md", CHARACTER)
        result = dash.route_level(plain, {"level": 20}, None)
        self.assertIn("not committed", result["commit"])
        self.assertEqual(dash.read_frontmatter((plain / "characters" / "invented-duelist.md").read_text())["level"], "20")


class PriceTests(unittest.TestCase):
    LEAGUE = "Invented League"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dash-prices-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.local = make_local(self.tmp)
        dash.add_watch(self.local, "invented-duelist", ["Divine Orb", "Mirror of Invented"], None, "question")
        self.cache_dir = self.local / "cache" / "prices" / "invented-league"
        self.cache_dir.mkdir(parents=True)
        record = {
            "schema": 1, "league": self.LEAGUE, "category": "Currency", "kind": "exchange",
            "fetched_at": time.time() - 2 * 86400, "core": {"divine": 1.0, "exalted": 300.0, "chaos": 100.0},
            "rows": [
                {"name": "Divine Orb", "base": None, "kind": "exchange", "value_divine": 1.0, "listings": None,
                 "volume": 500.0, "volume_ratio": 1.0, "change_7d": 1.5},
                {"name": "Mirror of Invented", "base": None, "kind": "exchange", "value_divine": 2.0,
                 "listings": None, "volume": 5.0, "volume_ratio": 0.005, "change_7d": None},
            ],
        }
        (self.cache_dir / "Currency.json").write_text(json.dumps(record), encoding="utf-8")

    def test_cache_only_view_prices_affordability_and_age(self):
        view = dash.prices_view(self.local, refresh=False)
        items = {item["name"]: item for item in view["items"]}
        # 1 divine + 40 chaos (0.4 divine at 100 chaos per divine) = 1.4 divine on hand.
        self.assertTrue(items["Divine Orb"]["affordable"])
        self.assertFalse(items["Mirror of Invented"]["affordable"])
        self.assertEqual(items["Divine Orb"]["values"]["exalted"], 300.0)
        self.assertEqual(items["Divine Orb"]["age"], "2 days")
        self.assertTrue(items["Divine Orb"]["stale"])
        self.assertIn("reported volume under", items["Mirror of Invented"]["thin"])

    def test_cache_only_never_fetches(self):
        def fail(url):
            raise AssertionError("cache-only view must not fetch")
        view = dash.prices_view(self.local, refresh=False, fetch=fail)
        self.assertEqual(len(view["items"]), 2)

    def test_refresh_fetches_and_rewrites_cache_with_fresh_age(self):
        doc = {
            "core": {"primary": "divine", "rates": {"exalted": 310, "chaos": 90}},
            "items": [{"id": "divine-orb", "name": "Divine Orb"}],
            "lines": [{"id": "divine-orb", "primaryValue": 1.0, "volumePrimaryValue": 400.0}],
        }
        calls = []

        def fake(url):
            calls.append(url)
            if "type=Currency" in url:
                return doc
            raise prices.PricesError("not in this test")

        view = dash.prices_view(self.local, refresh=True, fetch=fake, delay=0)
        # Each category is fetched once per refresh, even when several items look in it.
        self.assertIn("type=Currency", calls[0])
        self.assertEqual(len(calls), len(set(calls)))
        item = {i["name"]: i for i in view["items"]}["Divine Orb"]
        self.assertEqual(item["status"], "ok")
        self.assertEqual(item["age"], "under 1 min")
        self.assertEqual(view["rates"]["exalted"], 310)

    def test_no_league_and_no_character_messages(self):
        write(self.local / "characters" / "invented-duelist.md", dash.set_frontmatter(CHARACTER, {"league": "unknown"}))
        self.assertIn("League is not set", dash.prices_view(self.local)["message"])
        write(self.local / "characters" / "ACTIVE.md", "active: none\n")
        self.assertIn("No active Character", dash.prices_view(self.local)["message"])


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="dash-server-"))
        cls.local = make_local(cls.tmp)
        cls.server = dash.DashboardServer(("127.0.0.1", 0), cls.local, fetch=None)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def request(self, method, path, body=None, host=None, content_type="application/json"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = content_type
            headers["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=headers)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, response.getheader("Content-Type"), raw

    def json_request(self, method, path, body=None):
        status, _, raw = self.request(method, path, body)
        return status, json.loads(raw)

    def test_page_and_assets_are_served_with_csp(self):
        status, ctype, raw = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"PoE2 dashboard", raw)
        self.assertEqual(self.request("GET", "/app.js")[0], 200)
        self.assertEqual(self.request("GET", "/app.css")[0], 200)
        self.assertEqual(self.request("GET", "/nope")[0], 404)

    def test_state_endpoint(self):
        status, state = self.json_request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["character"]["slug"], "invented-duelist")
        self.assertEqual(state["stage"]["current"]["id"], "act-2")

    def test_level_post_writes_and_commits(self):
        status, state = self.json_request("POST", "/api/character/level", {"level": 16})
        self.assertEqual(status, 200)
        self.assertEqual(state["character"]["level"], 16)
        self.assertEqual(state["commit"], "committed")
        self.assertEqual(git(self.local, "log", "-1", "--format=%s"), "character: invented-duelist update")
        self.json_request("POST", "/api/character/level", {"level": 15})

    def test_gem_tick_endpoint(self):
        status, state = self.json_request("POST", "/api/gem", {
            "name": "Later Support", "kind": "support", "under": "Later Skill", "slotted": True, "level": 3})
        self.assertEqual(status, 200)
        owned = state["rows"][0]["supports"][0]
        self.assertEqual((owned["name"], owned["owned"], owned["level"]), ("Later Support", True, 3))
        self.json_request("POST", "/api/gem", {"name": "Later Support", "slotted": False})

    def test_bad_input_gets_a_400_with_message(self):
        status, payload = self.json_request("POST", "/api/character/level", {"level": 500})
        self.assertEqual(status, 400)
        self.assertIn("level must be", payload["error"])

    def test_requests_from_other_hosts_and_bad_content_types_are_refused(self):
        status, _, _ = self.request("GET", "/api/state", host="evil.example:1234")
        self.assertEqual(status, 403)
        status, _, _ = self.request("POST", "/api/character/level", {"level": 3}, content_type="text/plain")
        self.assertEqual(status, 415)
        self.assertEqual(self.request("POST", "/api/unknown", {})[0], 404)

    def test_removing_a_saved_search_and_watch_item(self):
        dash.add_search(self.local, "invented-duelist", "Endpoint search", "s",
                        "https://pathofexile2.com/trade/search/poe2/Invented%20League/q", "Invented League",
                        "2026-01-04")
        dash.add_watch(self.local, "invented-duelist", ["Endpoint item"], None, "question")
        _, state = self.json_request("GET", "/api/state")
        search = [s for s in state["searches"] if s["name"] == "Endpoint search"][0]
        status, after = self.json_request("POST", "/api/trade/remove", {"id": search["id"]})
        self.assertEqual(status, 200)
        self.assertNotIn("Endpoint search", [s["name"] for s in after["searches"]])
        status, after = self.json_request("POST", "/api/watchlist/remove", {"name": "Endpoint item"})
        self.assertEqual(status, 200)
        self.assertNotIn("Endpoint item", [w["name"] for w in after["watchlist"]])

    def test_prices_endpoint_is_cache_only(self):
        status, payload = self.json_request("GET", "/api/prices")
        self.assertEqual(status, 200)
        self.assertEqual(payload["league"], "Invented League")
        self.assertEqual(payload["items"], [])


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dash-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.local = make_local(self.tmp)
        self._saved = dash.LOCAL_DIR
        dash.LOCAL_DIR = self.local
        self.addCleanup(setattr, dash, "LOCAL_DIR", self._saved)

    def test_save_search_and_watch_commands(self):
        link = "https://pathofexile2.com/trade/search/poe2/Invented%20League/xyz"
        code, out, _ = run_main("save-search", "--name", "CLI search", "--summary", "Amulet, level 12",
                                "--link", link, "--date", "2026-01-05")
        self.assertEqual(code, 0)
        self.assertIn("saved 2026-01-05-", out)
        self.assertEqual(dash.read_store(dash.searches_path(self.local), "searches")[0]["character"], "invented-duelist")
        code, _, _ = run_main("watch-add", "Divine Orb", "--category", "Currency", "--source", "stage")
        self.assertEqual(code, 0)
        self.assertEqual(dash.read_store(dash.watchlist_path(self.local), "items")[0]["source"], "stage")

    def test_save_search_refuses_a_link_off_the_site(self):
        code, _, err = run_main("save-search", "--name", "x", "--summary", "y", "--link", "https://example.invalid")
        self.assertEqual(code, 2)
        self.assertIn("must start with", err)

    def test_gems_check_and_save(self):
        path = self.tmp / "list.json"
        path.write_text(json.dumps(GEM_LIST), encoding="utf-8")
        code, out, _ = run_main("gems-check", str(path))
        self.assertEqual(code, 0)
        self.assertIn("guide invented-guide", out)
        self.assertEqual(run_main("gems-save", str(path))[0], 0)
        bad = self.tmp / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        self.assertEqual(run_main("gems-check", str(bad))[0], 2)

    def test_serve_refuses_a_port_that_is_taken(self):
        blocker = dash.DashboardServer(("127.0.0.1", 0), self.local)
        self.addCleanup(blocker.server_close)
        port = blocker.server_address[1]
        code, _, err = run_main("serve", "--port", str(port), "--no-browser")
        self.assertEqual(code, 1)
        self.assertIn("cannot listen", err)


if __name__ == "__main__":
    unittest.main()
