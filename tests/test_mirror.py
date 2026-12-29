"""Offline tests for scripts/mirror.py. No network access.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import mirror  # noqa: E402


class FakeWiki:
    """Answers the subset of the MediaWiki API that mirror.py uses."""

    def __init__(self, pages):
        # pages: {title: (revid, timestamp, wikitext)}
        self.pages = dict(pages)
        self.calls = []

    def get(self, **params):
        self.calls.append(params)
        if params.get("list") == "allpages":
            titles = sorted(self.pages)
            start = params.get("apcontinue")
            if start:
                titles = [t for t in titles if t >= start]
            size = int(params["aplimit"])
            chunk = titles[:size]
            data = {"query": {"allpages": [{"title": t} for t in chunk]}}
            if len(titles) > size:
                data["continue"] = {"apcontinue": titles[size], "continue": "-||"}
            return data
        if params.get("prop") == "revisions":
            requested = params["titles"].split("|")
            pages = []
            for title in requested:
                if title not in self.pages:
                    pages.append({"title": title, "missing": True})
                    continue
                revid, timestamp, content = self.pages[title]
                rev = {"revid": revid, "timestamp": timestamp}
                if "content" in params.get("rvprop", ""):
                    rev["slots"] = {"main": {"content": content}}
                pages.append({"title": title, "revisions": [rev]})
            return {"query": {"pages": pages}}
        raise AssertionError(f"unexpected call {params}")


def quiet_api(wiki):
    api = mirror.Api(delay=0, sleep=lambda s: None, clock=lambda: 0.0)
    api.get = wiki.get
    return api


class NameTests(unittest.TestCase):
    def test_unsafe_characters_become_underscores(self):
        self.assertEqual(mirror.base_name("Foo/Bar: baz?"), "Foo_Bar_baz")

    def test_leading_dots_and_empty_titles_are_safe(self):
        self.assertEqual(mirror.base_name("..hidden"), "hidden")
        self.assertEqual(mirror.base_name("???"), "untitled")

    def test_long_titles_are_truncated(self):
        self.assertLessEqual(len(mirror.base_name("x" * 400)), 120)

    def test_case_colliding_titles_get_distinct_names(self):
        taken = set()
        names = mirror.assign_filenames(["Ice Shot", "ice shot"], taken)
        self.assertEqual(len({n.casefold() for n in names.values()}), 2)
        self.assertEqual(names["Ice Shot"], "Ice_Shot.md")

    def test_existing_names_do_not_move(self):
        taken = {"ice_shot.md"}
        names = mirror.assign_filenames(["Ice Shot"], taken)
        self.assertNotEqual(names["Ice Shot"].casefold(), "ice_shot.md")

    def test_page_url_uses_underscores(self):
        self.assertEqual(
            mirror.page_url("Uncut Skill Gems"),
            "https://www.poe2wiki.net/wiki/Uncut_Skill_Gems",
        )


class FrontMatterTests(unittest.TestCase):
    def test_quotes_in_titles_are_escaped(self):
        text = mirror.page_document('Say "hi"', [("revision_id", 7)], "body")
        self.assertTrue(text.startswith("---\ntitle: \"Say \\\"hi\\\"\""))
        self.assertIn("revision_id: 7", text)
        self.assertIn("license: \"CC BY-NC-SA 3.0\"", text)

    def test_redirect_detection(self):
        self.assertEqual(mirror.parse_redirect("#REDIRECT [[Uncut Gems#Top]]"), "Uncut Gems")
        self.assertIsNone(mirror.parse_redirect("Just an article"))


class AtomicWriteTests(unittest.TestCase):
    def test_writes_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sub" / "a.md"
            mirror.atomic_write(target, "hello\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "hello\n")
            self.assertEqual([p.name for p in target.parent.iterdir()], ["a.md"])


class AgeTests(unittest.TestCase):
    def test_parse_age(self):
        self.assertEqual(mirror.parse_age("7d"), 7 * 86400)
        self.assertEqual(mirror.parse_age("36h"), 36 * 3600)

    def test_invalid_age_is_rejected(self):
        with self.assertRaises(Exception):
            mirror.parse_age("seven days")


class HtmlToTextTests(unittest.TestCase):
    def test_skips_edit_links_and_scripts(self):
        html = ('<div><h2>Gems<span class="mw-editsection">[edit]</span></h2>'
                '<script>var x=1;</script><p>Uncut gems are <b>rare</b>.</p></div>')
        text = mirror.html_to_text(html)
        self.assertIn("## Gems", text)
        self.assertIn("Uncut gems are rare.", text)
        self.assertNotIn("edit", text)
        self.assertNotIn("var x", text)

    def test_lists_and_tables_stay_readable(self):
        html = ("<ul><li>Level 1</li><li>Level 20</li></ul>"
                "<table><tr><th>Gem</th><th>Cost</th></tr><tr><td>Fixture Strike</td><td>1</td></tr></table>")
        text = mirror.html_to_text(html)
        self.assertIn("- Level 1", text)
        self.assertIn("- Level 20", text)
        self.assertIn("Gem | Cost", text)
        self.assertIn("Fixture Strike | 1", text)

    def test_reference_markers_are_dropped(self):
        html = '<p>Fact<sup class="reference">[1]</sup> here.</p>'
        self.assertEqual(mirror.html_to_text(html).strip(), "Fact here.")


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "official-wiki"
        self.clock = 1_800_000_000.0

    def tearDown(self):
        self.tmp.cleanup()

    def refresh(self, wiki, **kwargs):
        logs = []
        result = mirror.refresh(quiet_api(wiki), self.root, now=self.clock,
                                log=logs.append, **kwargs)
        return result, logs

    def test_first_run_writes_all_pages_then_second_run_downloads_nothing(self):
        wiki = FakeWiki({
            "Alpha": (1, "2026-01-01T00:00:00Z", "Alpha text"),
            "Beta": (2, "2026-01-02T00:00:00Z", "#REDIRECT [[Alpha]]"),
        })
        result, _ = self.refresh(wiki)
        self.assertEqual(result["written"], 2)
        self.assertTrue((self.root / "pages" / "Alpha.md").exists())
        state = mirror.load_state(self.root)
        self.assertEqual(state["pages"]["Beta"]["redirect_to"], "Alpha")
        self.assertIsNotNone(state["last_refresh_completed"])
        self.assertFalse(state["refresh_in_progress"])

        wiki.calls.clear()
        result, _ = self.refresh(wiki)
        self.assertEqual(result["written"], 0)
        self.assertEqual(result["unchanged"], 2)
        contents_calls = [c for c in wiki.calls if "content" in c.get("rvprop", "")]
        self.assertEqual(contents_calls, [])

    def test_only_changed_revisions_are_downloaded_and_deletions_removed(self):
        wiki = FakeWiki({
            "Alpha": (1, "t1", "old"),
            "Gone": (3, "t1", "bye"),
        })
        self.refresh(wiki)
        wiki.pages["Alpha"] = (10, "t2", "new")
        del wiki.pages["Gone"]
        result, _ = self.refresh(wiki)
        self.assertEqual(result["written"], 1)
        self.assertEqual(result["deleted"], 1)
        text = (self.root / "pages" / "Alpha.md").read_text(encoding="utf-8")
        self.assertIn("revision_id: 10", text)
        self.assertIn("new", text)
        self.assertFalse((self.root / "pages" / "Gone.md").exists())
        self.assertNotIn("Gone", mirror.load_state(self.root)["pages"])

    def test_limit_run_does_not_delete_or_mark_complete(self):
        wiki = FakeWiki({"Alpha": (1, "t", "a"), "Beta": (2, "t", "b"), "Gamma": (3, "t", "c")})
        self.refresh(wiki)
        del wiki.pages["Gamma"]
        result, _ = self.refresh(wiki, limit=1)
        self.assertTrue(result["partial"])
        self.assertTrue((self.root / "pages" / "Gamma.md").exists())

    def test_if_older_than_skips_a_fresh_mirror(self):
        wiki = FakeWiki({"Alpha": (1, "t", "a")})
        self.refresh(wiki)
        wiki.calls.clear()
        result, logs = self.refresh(wiki, if_older_than=7 * 86400)
        self.assertTrue(result.get("skipped"))
        self.assertEqual(wiki.calls, [])

    def test_if_older_than_runs_when_stale(self):
        wiki = FakeWiki({"Alpha": (1, "t", "a")})
        self.refresh(wiki)
        self.clock += 8 * 86400
        result, _ = self.refresh(wiki, if_older_than=7 * 86400)
        self.assertNotIn("skipped", result)

    def test_missing_page_during_fetch_is_removed(self):
        wiki = FakeWiki({"Alpha": (1, "t", "a")})
        self.refresh(wiki)
        wiki.pages["Alpha"] = (2, "t", "b")
        original = wiki.get

        def vanish_on_content(**params):
            if "content" in params.get("rvprop", ""):
                wiki.pages.pop("Alpha", None)
            return original(**params)

        wiki.get = vanish_on_content
        self.refresh(wiki)
        self.assertFalse((self.root / "pages" / "Alpha.md").exists())


class ApiRetryTests(unittest.TestCase):
    def test_maxlag_is_retried_with_backoff(self):
        bodies = [
            {"error": {"code": "maxlag", "info": "busy"}},
            {"query": {"allpages": []}},
        ]
        sleeps = []

        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        api = mirror.Api(delay=0, sleep=sleeps.append, clock=lambda: 0.0)
        with mock.patch.object(mirror.urllib.request, "urlopen",
                               side_effect=[FakeResponse(b) for b in bodies]):
            data = api.get(action="query", list="allpages")
        self.assertEqual(data, {"query": {"allpages": []}})
        self.assertIn(5.0, sleeps)

    def test_requests_are_paced_and_identify_the_tool(self):
        sleeps = []
        clock_values = iter([0.0, 0.2, 0.2, 5.0])
        api = mirror.Api(delay=1.0, sleep=sleeps.append, clock=lambda: next(clock_values))

        class FakeResponse:
            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        seen_headers = []

        def fake_urlopen(request, timeout):
            seen_headers.append(request.get_header("User-agent"))
            return FakeResponse()

        with mock.patch.object(mirror.urllib.request, "urlopen", side_effect=fake_urlopen):
            api.get(action="query")
            api.get(action="query")
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 0.8)
        self.assertTrue(seen_headers[0].startswith("poe2-assistant-mirror/"))


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "official-wiki"
        wiki = FakeWiki({
            "Uncut Skill Gems": (1, "t", "Uncut skill gems drop at level 1 to 20."),
            "Uncut Gems": (2, "t", "#REDIRECT [[Uncut Skill Gems]]"),
            "Trading": (3, "t", "Trade with other players. Market filters here."),
            "Ice Shot": (4, "t", "Ice Shot fires a projectile."),
        })
        mirror.refresh(quiet_api(wiki), self.root, now=1.0, log=lambda m: None)

    def tearDown(self):
        self.tmp.cleanup()

    def test_title_match_ranks_first_and_follows_redirects(self):
        results = mirror.search_mirror(self.root, "uncut gems")
        self.assertEqual(results[0]["title"], "Uncut Skill Gems")
        self.assertEqual(results[0]["via"], "Uncut Gems")
        self.assertEqual(results[0]["match"], "title")

    def test_body_match_is_found(self):
        results = mirror.search_mirror(self.root, "market filters")
        self.assertEqual([r["title"] for r in results], ["Trading"])
        self.assertTrue(results[0]["match"].startswith("body"))

    def test_empty_mirror_gives_a_clear_error(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(mirror.MirrorError):
                mirror.search_mirror(Path(empty) / "none", "anything")


class StatusTests(unittest.TestCase):
    def test_status_before_any_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = mirror.status_text(Path(tmp) / "none", now=0)
            self.assertIn("never", text)


if __name__ == "__main__":
    unittest.main()
