"""Tests for scripts/import_mobalytics.py.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "mobalytics"

_spec = importlib.util.spec_from_file_location("import_mobalytics", ROOT / "scripts" / "import_mobalytics.py")
im = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(im)


def load_fixture_document(name="minimal_guide.html"):
    html = (FIXTURES / name).read_text(encoding="utf-8")
    state, _ = im.parse_state(im.extract_state_source(html))
    _, doc = im.find_guide_document(state)
    return state, doc


class UndefinedHandlingTests(unittest.TestCase):
    def test_bare_undefined_becomes_null(self):
        state, count = im.parse_state('{"a": undefined, "b": [undefined, 1]}')
        self.assertEqual(state, {"a": None, "b": [None, 1]})
        self.assertEqual(count, 2)

    def test_undefined_inside_strings_is_untouched(self):
        source = r'{"text": "undefined stays, \"undefined\" too", "c": undefined}'
        state, count = im.parse_state(source)
        self.assertEqual(state["text"], 'undefined stays, "undefined" too')
        self.assertIsNone(state["c"])
        self.assertEqual(count, 1)

    def test_undefined_inside_a_longer_word_is_untouched(self):
        state, count = im.parse_state('{"keyundefined": 2, "b": undefined}')
        self.assertEqual(state, {"keyundefined": 2, "b": None})
        self.assertEqual(count, 1)


class ExtractionTests(unittest.TestCase):
    def test_state_object_is_balanced_across_strings_and_stops_at_its_end(self):
        html = 'x window.__PRELOADED_STATE__={"a":"}{ ] [","b":[1,{"c":2}]}; trailing {junk]'
        self.assertEqual(im.extract_state_source(html), '{"a":"}{ ] [","b":[1,{"c":2}]}')

    def test_missing_state_is_refused_with_a_clear_message(self):
        with self.assertRaises(im.Refusal) as ctx:
            im.extract_state_source("<html><body>no state</body></html>")
        self.assertIn("preloaded state not found", str(ctx.exception))

    def test_unclosed_state_is_refused(self):
        with self.assertRaises(im.Refusal) as ctx:
            im.extract_state_source('window.__PRELOADED_STATE__={"a": [1, 2}')
        self.assertIn("never closed", str(ctx.exception))


class FixtureImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.summary = im.build(FIXTURES / "minimal_guide.html")
        cls.act1 = cls.files["01-act-1.md"]
        cls.act2 = cls.files["02-act-2.md"]
        cls.overview = cls.files["overview.md"]
        cls.guide = json.loads(cls.files["guide.json"])

    def test_tab_names_and_order_come_from_the_page(self):
        titles = [t["title"] for t in self.summary["tabs"]]
        self.assertEqual(titles, ["Act 1", "Act 2"])
        self.assertEqual(self.summary["tab_files"], ["01-act-1.md", "02-act-2.md"])

    def test_nested_weapon_sets_are_listed_one_row_per_set(self):
        self.assertIn("| Main hand (set 1) | Fixture Sword A |", self.act1)
        self.assertIn("| Main hand (set 2) | Fixture Sword B |", self.act1)
        self.assertNotIn("Off hand (set 1) | Fixture", self.act1)
        self.assertIn("## Equipment (4 items)", self.act1)

    def test_weapon_set_runes_and_provided_skill_are_kept(self):
        self.assertIn("runes: `lesser-storm-rune`; provides Punch; blocks off-hand", self.act1)

    def test_empty_slots_are_listed_as_not_equipped(self):
        self.assertIn("Not equipped: Flask 1, Main hand (set 3), Off hand (set 1).", self.act1)

    def test_tab_with_missing_slots_still_imports(self):
        self.assertIn("## Equipment (1 item)", self.act2)
        self.assertIn("| Amulet | Fixture Amulet Two | no |", self.act2)
        self.assertIn("No skill gems in this tab.", self.act2)
        self.assertIn("Main tree: 0 nodes; named 0, unnamed 0", self.act2)

    def test_unnamed_passives_stay_unnamed_and_ids_stay_in_json(self):
        self.assertIn("Main tree: 3 nodes; named 1, unnamed 2", self.act1)
        self.assertIn("1. Guts and Glory (notable, `node-1`)", self.act1)
        self.assertNotIn("node-2 (", self.act1)
        self.assertNotIn("node-3 (", self.act1)
        guide_text = self.files["guide.json"]
        self.assertIn('"node-2"', guide_text)
        self.assertIn('"node-3"', guide_text)

    def test_passive_in_weapon_set_is_counted_per_set(self):
        self.assertIn("Weapon set 1: 1 node; named 0, unnamed 1.", self.act1)
        self.assertIn("Weapon set 2: not set.", self.act1)

    def test_unknown_gem_support_is_not_renamed(self):
        self.assertIn("supports in order: Shattering Parry, `mystery-support`.", self.act1)
        self.assertIn("**Fixture Strike** (level not stated): no supports.", self.act1)

    def test_undefined_is_converted_and_string_text_is_unchanged(self):
        self.assertIsNone(self.guide["data"]["buildVariants"]["values"][0]["squireEquipment"])
        self.assertIn("the word undefined stays", self.act1)
        self.assertEqual(self.summary["undefined_converted"], 2)

    def test_reader_comments_and_viewer_data_are_removed(self):
        combined = "\n".join(self.files.values())
        self.assertNotIn("reader-one", combined)
        self.assertNotIn("A reader comment", combined)
        self.assertNotIn("viewerVote", self.files["guide.json"])
        self.assertNotIn("isFavorite", self.files["guide.json"])
        self.assertNotIn("mixpanelSlug", self.files["guide.json"])

    def test_guide_json_holds_the_guide_document_only(self):
        text = self.files["guide.json"]
        self.assertNotIn("poe2State", text)
        self.assertNotIn("accountStore", text)
        self.assertNotIn("browserState", text)
        self.assertEqual(self.guide["slugifiedName"], "fixture-guide")
        self.assertIn("buildVariants", self.guide["data"])

    def test_coverage_ignores_guide_json_and_reports_dropped_markdown_text(self):
        files = dict(self.files)
        files["02-act-2.md"] = files["02-act-2.md"].replace("Act 2 tab text.", "")
        files["01-act-1.md"] = files["01-act-1.md"].replace("Subtitle text kept.", "")
        _, missing = im.find_missing_text(self.guide, files)
        self.assertIn("Act 2 tab text.", missing)
        self.assertIn("Subtitle text kept.", missing)
        self.assertNotIn("Act 1 tab text.", missing)

    def test_no_guide_text_is_lost(self):
        self.assertGreater(self.summary["text_runs"], 0)
        self.assertEqual(self.summary["text_missing"], [])

    def test_rich_text_bold_links_and_nested_lists_survive(self):
        self.assertIn("**Bold line** then a link", self.overview)
        self.assertIn("[https://example.invalid/guide](https://example.invalid/guide)", self.overview)
        self.assertIn("- Outer item with [Fixture Strike](https://mobalytics.gg/poe-2/database/gems/fixture-strike)", self.overview)
        self.assertIn("  1. Inner numbered item", self.overview)

    def test_widget_notes_are_kept_in_the_tab_file(self):
        self.assertIn("### Equipment notes", self.act1)
        self.assertIn("Equipment note for act one.", self.act1)
        self.assertIn("Passive note: weapon set 2 is empty in this fixture.", self.act1)

    def test_tab_text_is_rendered(self):
        self.assertIn("Act 1 tab text. **Bold tab sentence, the word undefined stays.**", self.act1)

    def test_overview_has_author_source_and_update_date(self):
        self.assertIn("- Source page: https://mobalytics.gg/poe-2/builds/fixture-guide-slug", self.overview)
        self.assertIn("- Author: fixture-author", self.overview)
        self.assertIn("- Last updated: 2026-01-02T00:00:00Z", self.overview)

    def test_missing_faq_is_stated_not_invented(self):
        self.assertIn("No FAQ section exists in the saved page.", self.overview)

    def test_trade_links_are_kept(self):
        self.assertIn("[trade](https://example.invalid/trade/amulet)", self.act1)


class ChangedStructureTests(unittest.TestCase):
    def test_renamed_build_variants_are_refused_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = im.main([str(FIXTURES / "changed_structure.html"), "--out", str(out)])
            self.assertEqual(code, 1)
            self.assertFalse(out.exists())
            self.assertIn("guide document not found", err.getvalue())
            self.assertIn("buildVariants", err.getvalue())
            self.assertIn("Nothing was written", err.getvalue())

    def test_missing_guide_state_names_what_was_not_found(self):
        with self.assertRaises(im.Refusal) as ctx:
            im.build(FIXTURES / "no_state.html")
        self.assertIn("preloaded state not found", str(ctx.exception))

    def test_missing_tab_names_are_refused(self):
        _, doc = load_fixture_document()
        for node in doc["content"]:
            if "childrenVariants" in (node.get("data") or {}):
                del node["data"]["childrenVariants"]
        with self.assertRaises(im.Refusal) as ctx:
            im.read_tabs(doc)
        self.assertIn("tab names not found", str(ctx.exception))

    def test_tab_with_no_matching_variant_is_refused(self):
        _, doc = load_fixture_document()
        for node in doc["content"]:
            if "childrenVariants" in (node.get("data") or {}):
                node["data"]["childrenVariants"][1]["id"] = "no-such-variant"
        with self.assertRaises(im.Refusal) as ctx:
            im.read_tabs(doc)
        self.assertIn("no build variant with id no-such-variant", str(ctx.exception))

    def test_tab_without_equipment_is_refused(self):
        _, doc = load_fixture_document()
        doc["data"]["buildVariants"]["values"][1].pop("equipment")
        with self.assertRaises(im.Refusal) as ctx:
            im.read_tabs(doc)
        self.assertIn("'equipment' section", str(ctx.exception))


class CommentRemovalTests(unittest.TestCase):
    def test_comment_counts_are_removed_at_every_level(self):
        doc = {"comments": {"stats": {"totalComments": 437}}, "featured": {"slug": "x", "comments": {"stats": {"totalComments": 38}}}, "keep": 1}
        cleaned = im.redact(doc, Counter())
        self.assertEqual(cleaned, {"featured": {"slug": "x"}, "keep": 1})

    def test_fixture_output_has_no_comment_counts(self):
        files, _ = im.build(FIXTURES / "minimal_guide.html")
        self.assertNotIn("totalComments", files["guide.json"])
        self.assertNotIn("NgfDocumentCmWidgetCommentsV1", files["guide.json"])
        self.assertNotIn("omitted", files["guide.json"])
        self.assertNotIn("A reader comment", "".join(files.values()))


class QuestRewardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.summary = im.build(FIXTURES / "minimal_guide.html")
        cls.act1 = cls.files["01-act-1.md"]
        cls.act2 = cls.files["02-act-2.md"]
        cls.overview = cls.files["overview.md"]

    def test_quest_reward_is_rendered_in_the_act_tab_it_names(self):
        self.assertIn("## Quest rewards", self.act1)
        self.assertIn("- Fixture Quest One, Fixture Area: Grants Two Weapon Set Passive Skill Points.", self.act1)
        self.assertNotIn("Fixture Quest Two", self.act1)

    def test_second_act_gets_only_its_own_quest(self):
        self.assertIn("- Fixture Quest Two, Fixture Town: Skill Gem(Lv 13), Delirium Drop.", self.act2)
        self.assertNotIn("Fixture Quest One", self.act2)

    def test_quest_for_an_act_without_a_tab_goes_to_the_overview(self):
        self.assertIn("## Quest rewards not matched to a tab", self.overview)
        self.assertIn("- Fixture Quest Six, Fixture Dream:", self.overview)
        self.assertNotIn("Fixture Quest Six", self.act1 + self.act2)

    def test_absent_choice_is_stated_not_invented(self):
        self.assertIn("Reward choice: the data names no choice between rewards.", self.act1)

    def test_several_rewards_for_one_quest_are_named(self):
        doc = {"data": {"questRewards": {"quests": [
            {"quest": {"name": "Pick Quest", "act": "Act 3", "rewards": ["a", "b"]},
             "reward": {"bakedDescription": "Choice A or Choice B"}},
        ]}}}
        entries = im.quest_reward_entries(doc)
        self.assertEqual(im.quest_choice_note(entries),
                         "Reward choice: the data lists more than one reward for: Pick Quest.")

    def test_act_numbers_read_act_tabs_and_quests(self):
        self.assertEqual(im.act_numbers("Act 1"), {1})
        self.assertEqual(im.act_numbers("Act 5/6"), {5, 6})
        self.assertEqual(im.act_numbers("Act 4 - Essence of Abrasion sword (Level 40-50)"), {4})
        self.assertEqual(im.act_numbers("Lvl 75"), set())
        self.assertEqual(im.act_numbers(None), set())

    def test_level_tabs_get_no_quest_section(self):
        tabs = [{"title": "Lvl 75"}, {"title": "Act 6"}]
        unmatched = im.match_quests(tabs, [{"quest": {"act": "Act 6", "name": "Q"}, "reward": {}}])
        self.assertEqual(tabs[0]["quests"], [])
        self.assertEqual(tabs[1]["quests"][0]["quest"]["name"], "Q")
        self.assertEqual(unmatched, [])

    def test_missing_quest_block_is_not_an_error(self):
        self.assertEqual(im.quest_reward_entries({"data": {}}), [])
        self.assertEqual(im.quest_reward_entries({}), [])

    def test_summary_counts_quests_and_unmatched(self):
        self.assertEqual(self.summary["quests"], 3)
        self.assertEqual(self.summary["quests_unmatched"], 1)


class OutputTests(unittest.TestCase):
    def test_existing_output_directory_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            (out / "guide.json").write_text('{"keep": true}', encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = im.main([str(FIXTURES / "minimal_guide.html"), "--out", str(out)])
            self.assertEqual(code, 1)
            self.assertIn("already exists", err.getvalue())
            self.assertEqual((out / "guide.json").read_text(encoding="utf-8"), '{"keep": true}')
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["guide.json"])

    def test_end_to_end_writes_the_expected_files_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "out"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = im.main([str(FIXTURES / "minimal_guide.html"), "--out", str(out)])
            self.assertEqual(code, 0)
            names = sorted(p.name for p in out.iterdir())
            self.assertEqual(names, ["01-act-1.md", "02-act-2.md", "guide.json", "overview.md"])
            json.loads((out / "guide.json").read_text(encoding="utf-8"))
            report = stdout.getvalue()
            self.assertIn("Tabs found: 2", report)
            self.assertIn("Act 1: items 4, gems 2, supports 2, main tree nodes 3 (named 1, unnamed 2)", report)
            self.assertIn("Act 2: items 1, gems 0, supports 0, main tree nodes 0 (named 0, unnamed 0)", report)
            self.assertIn("missing: 0", report)
            self.assertIn("Quest rewards: 3 quests, 2 matched to act tabs, 1 in overview.md", report)


if __name__ == "__main__":
    unittest.main()
