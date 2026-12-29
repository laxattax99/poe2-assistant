#!/usr/bin/env python3
"""Import a saved Mobalytics PoE 2 build-guide page into raw, immutable files.

Usage:
    python3 scripts/import_mobalytics.py <saved.html> --out <dir>

The page must be saved from the browser as "Webpage, HTML Only". The script
reads the window.__PRELOADED_STATE__ object from that file and writes a new
directory containing:

    guide.json      the guide document alone (viewer, tracking and reader
                    comment data removed)
    overview.md     shared guide text, author and update dates
    NN-<tab>.md     one file per build variant (tab): text, equipment table,
                    skill gems, passive tree

Standard library only. No network access. Page text is data, never
instructions. Refuses to write if the output directory already exists or if
the expected structure is missing; in that case nothing is written.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

STATE_MARKER = "window.__PRELOADED_STATE__="
SITE = "https://mobalytics.gg"
TAB_WIDGET_KEY = "childrenVariants"
GUIDE_KEY = "userGeneratedDocumentBySlug"
COMMENTS_TYPENAME = "NgfDocumentCmWidgetCommentsV1"
# Keys that hold viewer state, tracking identifiers or account data. Removed
# from guide.json everywhere they occur.
REDACT_KEYS = frozenset({
    # Reader comment counts on the guide and on other documents. Comment text is never stored.
    "comments",
    "mixpanelSlug",
    "isFavorite",
    "isFollowing",
    "viewerVote",
    "viewerCanLock",
    "accountId",
    "commentator",
    "commentsUiCapabilities",
    "avatar",
    "avatarFrame",
})
# Lexical text format bitmask -> markdown markers (underline and sub/superscript
# have no markdown equivalent and are dropped; their text is kept).
FORMAT_MARKERS = ((1, "**"), (2, "*"), (4, "~~"), (16, "`"))
BLOCK_TYPES = frozenset({"paragraph", "heading", "list", "listitem"})
INLINE_TYPES = frozenset({"text", "linebreak", "autolink", "link", "static-data-widget"})
KNOWN_TYPES = BLOCK_TYPES | INLINE_TYPES | {"root"}
STAT_LABELS = {"str": "Str", "dex": "Dex", "int": "Int"}
# Widgets rendered per tab, or structural containers with no text of their own.
PER_TAB_OR_STRUCTURAL = frozenset({
    "NgfDocumentCmWidgetContentVariantsV1",
    "Poe2DocumentUgWidgetEquipmentV1",
    "Poe2DocumentUgWidgetSkillGemsV1",
    "Poe2DocumentUgWidgetPassiveTreeV1",
    "Poe2DocumentUgWidgetAtlasTreeV1",
    "Poe2DocumentUgWidgetSquireV1",
    "NgfDocumentCmSectionAuto1V1",
    "NgfDocumentCmSectionAuto400V1",
    "NgfDocumentCmSectionVideoAdV1",
})

_TOKEN_RE = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]]')
_UNDEFINED_RE = re.compile(r'("(?:[^"\\]|\\.)*")|\bundefined\b')


class Refusal(Exception):
    """The saved page does not contain the data this importer expects."""


# ---------------------------------------------------------------- extraction

def extract_state_source(html):
    """Return the text of the preloaded-state object (a balanced {...})."""
    at = html.find(STATE_MARKER)
    if at < 0:
        raise Refusal("preloaded state not found: no 'window.__PRELOADED_STATE__=' in the file")
    start = at + len(STATE_MARKER)
    if start >= len(html) or html[start] != "{":
        raise Refusal("preloaded state is not an object right after 'window.__PRELOADED_STATE__='")
    depth = 0
    for match in _TOKEN_RE.finditer(html, start):
        token = match.group(0)
        if token.startswith('"'):
            continue
        if token in ("{", "["):
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return html[start:match.end()]
    raise Refusal("preloaded state object is never closed in the file")


def parse_state(source):
    """Parse the state object, converting bare `undefined` (outside strings) to null.

    Returns (state, number_of_undefined_values_converted).
    """
    converted = [0]

    def replace(match):
        if match.group(1) is not None:
            return match.group(1)
        converted[0] += 1
        return "null"

    text = _UNDEFINED_RE.sub(replace, source)
    try:
        return json.loads(text), converted[0]
    except json.JSONDecodeError as exc:
        raise Refusal(f"preloaded state is not valid JSON even after converting undefined: {exc}")


def find_guide_document(state):
    """Find the guide document by its key, wherever the page nests it."""
    hits = []

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                here = f"{path}.{key}" if path else key
                if key == GUIDE_KEY and isinstance(value, dict):
                    data = value.get("data")
                    body = data.get("data") if isinstance(data, dict) else None
                    if isinstance(body, dict) and isinstance(body.get("buildVariants"), dict):
                        if value.get("error"):
                            raise Refusal(f"guide document at {here} reports an error: {value['error']}")
                        hits.append((here, data))
                walk(value, here)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                walk(item, f"{path}[{index}]")

    walk(state, "")
    if not hits:
        raise Refusal(
            f"guide document not found: no '{GUIDE_KEY}.data' with buildVariants in the preloaded state"
        )
    if len(hits) > 1:
        paths = ", ".join(path for path, _ in hits)
        raise Refusal(f"more than one guide document found ({paths}); refusing to guess")
    return hits[0]


def find_tab_widget(doc):
    for node in doc.get("content") or []:
        data = node.get("data") if isinstance(node, dict) else None
        if isinstance(data, dict) and isinstance(data.get(TAB_WIDGET_KEY), list):
            return node
    return None


def redact_comments(content):
    """Remove reader-comment widgets from the content list in place. Reader comments are out of scope."""
    keep = [n for n in content if not (isinstance(n, dict) and n.get("__typename") == COMMENTS_TYPENAME)]
    removed = len(content) - len(keep)
    content[:] = keep
    return removed


def redact(node, dropped):
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key in REDACT_KEYS:
                dropped[key] += 1
                continue
            out[key] = redact(value, dropped)
        return out
    if isinstance(node, list):
        return [redact(item, dropped) for item in node]
    return node


# ---------------------------------------------------------------- lexical rendering

def lexical_root(value):
    """Return the Lexical root node of a rich-text field, or None."""
    if isinstance(value, dict):
        if isinstance(value.get("value"), dict) and isinstance(value["value"].get("root"), dict):
            return value["value"]["root"]
        if isinstance(value.get("root"), dict):
            return value["root"]
    return None


class LexicalRenderer:
    """Converts Lexical JSON to markdown. Keeps all text, links and list structure."""

    def __init__(self):
        self.unknown = Counter()

    def document(self, root, base_level=1):
        """Render a root node. base_level shifts headings (h2 -> level 2 + base_level)."""
        self.base_level = base_level
        if not isinstance(root, dict):
            return ""
        return self.blocks(root.get("children") or [])

    def blocks(self, nodes):
        out = []
        pending = []

        def flush():
            if pending:
                text = self.inline(pending).strip()
                if text:
                    out.append(text)
                pending.clear()

        for node in nodes:
            if not isinstance(node, dict):
                continue
            kind = node.get("type")
            if kind == "paragraph":
                flush()
                text = self.inline(node.get("children") or []).strip()
                if text:
                    out.append(text)
            elif kind == "heading":
                flush()
                text = self.inline(node.get("children") or []).strip()
                level = self.heading_level(node.get("tag"))
                if text:
                    out.append("#" * level + " " + text)
            elif kind == "list":
                flush()
                out.append(self.list_block(node, 0))
            elif kind == "listitem":
                flush()
                out.append(self.list_block({"type": "list", "listType": "bullet", "children": [node]}, 0))
            else:
                if kind not in KNOWN_TYPES and kind not in INLINE_TYPES:
                    self.unknown[kind or "(no type)"] += 1
                pending.append(node)
        flush()
        return "\n\n".join(part for part in out if part)

    def heading_level(self, tag):
        number = 2
        if isinstance(tag, str) and re.fullmatch(r"h[1-6]", tag):
            number = int(tag[1])
        return min(6, number + self.base_level)

    def list_block(self, node, depth):
        ordered = node.get("listType") == "number"
        counter = node.get("start") or 1
        lines = []
        indent = "  " * depth
        for item in node.get("children") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") != "listitem":
                self.unknown[item.get("type") or "(no type) inside list"] += 1
            inline_nodes, nested = [], []
            for child in item.get("children") or []:
                if isinstance(child, dict) and child.get("type") == "list":
                    nested.append(child)
                else:
                    inline_nodes.append(child)
            marker = f"{counter}." if ordered else "-"
            counter += 1
            text = self.inline(inline_nodes).strip()
            lines.append(f"{indent}{marker} {text}".rstrip())
            for sub in nested:
                lines.append(self.list_block(sub, depth + 1))
        return "\n".join(lines)

    def inline(self, nodes):
        parts = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            kind = node.get("type")
            if kind == "text":
                parts.append(self.text(node))
            elif kind == "linebreak":
                parts.append("\n")
            elif kind in ("autolink", "link"):
                label = self.inline(node.get("children") or []).strip() or (node.get("url") or "")
                url = node.get("url") or ""
                parts.append(f"[{label}]({url})" if url else label)
            elif kind == "static-data-widget":
                label = node.get("label") or node.get("id") or ""
                link = node.get("link") or ""
                if link.startswith("/"):
                    link = SITE + link
                parts.append(f"[{label}]({link})" if link else label)
            elif kind in BLOCK_TYPES:
                parts.append(" " + self.inline(node.get("children") or []) + " ")
            else:
                if kind not in KNOWN_TYPES:
                    self.unknown[kind or "(no type)"] += 1
                if node.get("children"):
                    parts.append(self.inline(node["children"]))
                elif isinstance(node.get("text"), str):
                    parts.append(node["text"])
        return "".join(parts)

    def text(self, node):
        raw = node.get("text") or ""
        fmt = node.get("format") if isinstance(node.get("format"), int) else 0
        core = raw.strip()
        if not core:
            return raw
        lead = raw[: len(raw) - len(raw.lstrip())]
        trail = raw[len(raw.rstrip()):]
        for bit, marker in FORMAT_MARKERS:
            if fmt & bit:
                core = f"{marker}{core}{marker}"
        return lead + core + trail


def text_leaves(node, out):
    """Collect every text run and static-widget label from Lexical trees."""
    if isinstance(node, dict):
        if node.get("type") == "text" and isinstance(node.get("text"), str) and node["text"].strip():
            out.append(node["text"].strip())
        elif node.get("type") == "static-data-widget" and node.get("label"):
            out.append(str(node["label"]).strip())
        for value in node.values():
            text_leaves(value, out)
    elif isinstance(node, list):
        for item in node:
            text_leaves(item, out)
    return out


# ---------------------------------------------------------------- names

class Names:
    """Names come only from the page itself: gem labels, gem records, and passive priority lists."""

    def __init__(self):
        self._gems = {}
        self._gem_conflicts = set()
        self._passives = {}
        self._passive_conflicts = set()

    def add_gem(self, slug, name):
        if not isinstance(slug, str) or not isinstance(name, str) or not slug or not name:
            return
        if slug in self._gems and self._gems[slug] != name:
            self._gem_conflicts.add(slug)
        self._gems.setdefault(slug, name)

    def gem(self, slug):
        if slug in self._gem_conflicts:
            return None
        return self._gems.get(slug)

    def gem_label(self, slug):
        return self.gem(slug) or f"`{slug}`"

    def add_passive(self, slug, name, kind):
        if not isinstance(slug, str) or not isinstance(name, str) or not slug or not name:
            return
        if slug in self._passives and self._passives[slug][0] != name:
            self._passive_conflicts.add(slug)
        self._passives.setdefault(slug, (name, kind))

    def passive(self, slug):
        if slug in self._passive_conflicts:
            return None
        return self._passives.get(slug)

    @property
    def passive_conflicts(self):
        return sorted(self._passive_conflicts)


def collect_names(doc, tabs_variants):
    names = Names()
    collect_static_gem_labels(doc.get("content") or [], names)
    for variant in tabs_variants:
        gem_section = variant.get("skillGems") or {}
        for gem in gem_section.get("gems") or []:
            active = gem.get("activeSkill") or {}
            names.add_gem(active.get("gemSlug"), active.get("name"))
        for pg in gem_section.get("priorityGems") or []:
            if isinstance(pg, dict):
                names.add_gem(pg.get("gemSlug"), pg.get("name"))
        tree = variant.get("passiveTree") or {}
        for key in ("mainTree", "ascendancyTree"):
            block = tree.get(key) or {}
            for entry in block.get("priorityList") or []:
                if isinstance(entry, dict):
                    names.add_passive(entry.get("slug"), entry.get("name"), entry.get("type"))
    return names


def collect_static_gem_labels(node, names):
    """Gem slug -> label, from the page's own static gem widgets."""
    if isinstance(node, dict):
        if node.get("type") == "static-data-widget" and node.get("groupId") in (
            "activeSkillGems", "supportSkillGems"
        ):
            names.add_gem(node.get("id"), node.get("label"))
        for value in node.values():
            collect_static_gem_labels(value, names)
    elif isinstance(node, list):
        for item in node:
            collect_static_gem_labels(item, names)


# ---------------------------------------------------------------- structure

def read_tabs(doc):
    """Return the tabs in page order: name, widget id, variant id and variant data."""
    widget = find_tab_widget(doc)
    if widget is None:
        raise Refusal(f"tab names not found: no content widget with '{TAB_WIDGET_KEY}'")
    entries = widget["data"][TAB_WIDGET_KEY]
    values = doc["data"]["buildVariants"].get("values")
    if not isinstance(values, list) or not values:
        raise Refusal("build variants not found: data.buildVariants.values is missing or empty")
    by_id = {v.get("id"): v for v in values if isinstance(v, dict)}
    problems = []
    tabs = []
    for index, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            problems.append(f"tab entry {index} is not an object")
            continue
        title = entry.get("title")
        variant = by_id.get(entry.get("id"))
        if not isinstance(title, str) or not title.strip():
            problems.append(f"tab entry {index} has no title")
            continue
        if variant is None:
            problems.append(f"tab '{title}' has no build variant with id {entry.get('id')}")
            continue
        for key in ("equipment", "skillGems", "passiveTree"):
            if not isinstance(variant.get(key), dict):
                problems.append(f"tab '{title}' has no '{key}' section")
        if isinstance(variant.get("skillGems"), dict) and not isinstance(variant["skillGems"].get("gems"), list):
            problems.append(f"tab '{title}' has no skill gem list")
        if isinstance(variant.get("passiveTree"), dict) and not isinstance(
            (variant["passiveTree"].get("mainTree") or {}).get("selectedSlugs"), list
        ):
            problems.append(f"tab '{title}' has no main passive tree node list")
        if not isinstance(entry.get("description"), dict):
            problems.append(f"tab '{title}' has no description field")
        tabs.append({"index": index, "title": title.strip(), "entry": entry, "variant": variant})
    if len(entries) != len(values):
        problems.append(f"{len(entries)} tab names but {len(values)} build variants")
    if problems:
        raise Refusal("guide structure changed: " + "; ".join(problems))
    return tabs


# ---------------------------------------------------------------- formatting helpers

def count_noun(count, noun):
    return f"{count} {noun}" + ("" if count == 1 else "s")


def cell(text):
    if text is None or text == "":
        return "—"
    return str(text).replace("|", "\\|").replace("\n", " ")


def slot_label(key):
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key)
    text = re.sub(r"(?<=[a-zA-Z])(?=\d)", " ", text)
    return text[:1].upper() + text[1:].lower()


def item_rows(variant):
    """Yield one record per equipped item (weapon sets included), in source order."""
    rows = []
    empty = []
    equipment = variant["equipment"]
    for key, value in equipment.items():
        if key in ("priorityList", "chakras"):
            continue
        if not isinstance(value, dict):
            if value is None:
                empty.append(slot_label(key))
            continue
        if "commonItem" in value or "anointment" in value or "runes" in value:
            common = value.get("commonItem")
            if isinstance(common, dict):
                rows.append((slot_label(key), common, value))
            else:
                empty.append(slot_label(key))
            continue
        # Weapon sets: mainHand/offHand hold set1, set2, ...
        for set_key, set_value in value.items():
            label = f"{slot_label(key)} ({slot_label(set_key).lower()})"
            common = set_value.get("commonItem") if isinstance(set_value, dict) else None
            if isinstance(common, dict):
                rows.append((label, common, set_value))
            else:
                empty.append(label)
    return rows, empty


def mods_text(item):
    parts = []
    for ed in item.get("explicitDescriptions") or []:
        if not isinstance(ed, dict):
            continue
        text = ed.get("description") or ""
        tags = ed.get("modifiers") or []
        if tags:
            text += " [" + ", ".join(str(t) for t in tags) + "]"
        parts.append(text)
    affixes = []
    for mod in (item.get("prefixes") or []) + (item.get("suffixes") or []):
        if isinstance(mod, dict) and mod.get("slug"):
            affixes.append(mod["slug"])
    if affixes:
        parts.append("affixes: " + ", ".join(f"`{a}`" for a in affixes))
    return "; ".join(parts)


def must_have_text(item):
    flagged = []
    for ed in item.get("explicitDescriptions") or []:
        if isinstance(ed, dict) and ed.get("mustHave"):
            flagged.append(ed.get("description") or "")
    for mod in (item.get("prefixes") or []) + (item.get("suffixes") or []):
        if isinstance(mod, dict) and mod.get("mustHave"):
            flagged.append(f"`{mod.get('slug')}`")
    return "; ".join(flagged) if flagged else "none"


def notes_text(slot_value):
    notes = []
    runes = slot_value.get("runes") if isinstance(slot_value, dict) else None
    if runes:
        slugs = [r.get("slug") for r in runes if isinstance(r, dict) and r.get("slug")]
        if slugs:
            notes.append("runes: " + ", ".join(f"`{s}`" for s in slugs))
    provided = slot_value.get("providedSkill") if isinstance(slot_value, dict) else None
    if isinstance(provided, dict) and provided.get("name"):
        notes.append(f"provides {provided['name']}")
    if isinstance(slot_value, dict) and slot_value.get("blocksOffHand"):
        notes.append("blocks off-hand")
    if isinstance(slot_value, dict) and slot_value.get("anointment"):
        notes.append("anointment: " + json.dumps(slot_value["anointment"], ensure_ascii=False))
    return "; ".join(notes)


def trade_link(item):
    request = item.get("poe2TradeRequest")
    if isinstance(request, dict) and request.get("url"):
        return f"[trade]({request['url']})"
    return "—"


# ---------------------------------------------------------------- tab rendering

class TabReport:
    """Counts for one tab, used by the summary and by the proof step."""

    def __init__(self, tab):
        self.title = tab["title"]
        self.items = 0
        self.gems = 0
        self.supports = 0
        self.main_nodes = 0
        self.main_named = 0
        self.main_unnamed = 0
        self.unnamed_nodes_total = 0
        self.priority_missing = []


def render_equipment(tab, report, renderer):
    rows, empty = item_rows(tab["variant"])
    report.items = len(rows)
    lines = [f"## Equipment ({count_noun(len(rows), 'item')})", ""]
    if empty:
        lines.append("Not equipped: " + ", ".join(empty) + ".")
        lines.append("")
    lines.append("| Slot | Item | Unique | Modifiers | Must-have | Trade | Notes |")
    lines.append("|---|---|---|---|---|---|---|")
    for label, common, slot_value in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    cell(label),
                    cell(common.get("name")),
                    "yes" if common.get("isUnique") else "no",
                    cell(mods_text(common)),
                    cell(must_have_text(common)),
                    trade_link(common),
                    cell(notes_text(slot_value)),
                ]
            )
            + " |"
        )
    priority = tab["variant"]["equipment"].get("priorityList") or []
    if priority:
        names = [p.get("name") or p.get("slug") or "?" for p in priority if isinstance(p, dict)]
        lines.append("")
        lines.append(f"Priority list ({len(names)}, in order): " + "; ".join(names) + ".")
    return "\n".join(lines)


def render_gems(tab, report, names):
    section = tab["variant"]["skillGems"]
    gems = section.get("gems") or []
    report.gems = len(gems)
    supports_total = 0
    req = section.get("gemRequirements") or {}
    lines = ["## Skill gems", ""]
    if req:
        parts = [f"{STAT_LABELS.get(k, k)} {v}" for k, v in req.items()]
        lines.append("Requirements: " + ", ".join(parts) + ".")
        lines.append("")
    if not gems:
        lines.append("No skill gems in this tab.")
    for number, gem in enumerate(gems, 1):
        active = gem.get("activeSkill") if isinstance(gem, dict) else None
        if not isinstance(active, dict):
            lines.append(f"{number}. (gem without an active skill record; kept in guide.json)")
            continue
        name = active.get("name") or names.gem_label(active.get("gemSlug"))
        level = active.get("level")
        level_text = f"level {level}" if level is not None else "level not stated"
        supports = [names.gem_label(s.get("gemSlug")) for s in gem.get("subSkills") or [] if isinstance(s, dict)]
        supports_total += len(supports)
        extra = []
        if gem.get("weaponSet") is not None:
            extra.append(f"weapon set {gem['weaponSet']}")
        if gem.get("grantedByWeaponSet") is not None:
            extra.append(f"granted by weapon set {gem['grantedByWeaponSet']}")
        head = f"{number}. **{name}** ({level_text})" + (f" [{', '.join(extra)}]" if extra else "")
        if supports:
            lines.append(head + ": supports in order: " + ", ".join(supports) + ".")
        else:
            lines.append(head + ": no supports.")
    report.supports = supports_total
    priority = section.get("priorityGems") or []
    if priority:
        lines.append("")
        lines.append(f"Priority gems ({len(priority)}, in order):")
        for pg in priority:
            if not isinstance(pg, dict):
                continue
            label = pg.get("name") or names.gem_label(pg.get("gemSlug"))
            parent = pg.get("parentActiveSkillGemSlug")
            suffix = f" (for {names.gem_label(parent)})" if parent else ""
            lines.append(f"- {label}{suffix}")
    return "\n".join(lines)


def tree_locations(tree):
    """Map each selected passive id to the tree it sits in, for one tab."""
    locations = {}
    sources = (
        ("main tree", (tree.get("mainTree") or {}).get("selectedSlugs")),
        ("weapon set 1", (tree.get("set1Tree") or {}).get("selectedSlugs")),
        ("weapon set 2", (tree.get("set2Tree") or {}).get("selectedSlugs")),
        ("weapon set 3", (tree.get("set3Tree") or {}).get("selectedSlugs")),
        ("ascendancy", (tree.get("ascendancyTree") or {}).get("selectedSlugs")),
    )
    for label, slugs in sources:
        for slug in slugs or []:
            locations.setdefault(slug, label)
    return locations


def render_passives(tab, report, names):
    tree = tab["variant"]["passiveTree"]
    lines = ["## Passive tree", ""]
    main = tree.get("mainTree") or {}
    slugs = main.get("selectedSlugs") or []
    priority = main.get("priorityList") or []
    locations = tree_locations(tree)
    named = [slug for slug in slugs if names.passive(slug)]
    report.main_nodes = len(slugs)
    report.main_named = len(named)
    report.main_unnamed = len(slugs) - len(named)
    report.unnamed_nodes_total += report.main_unnamed
    lines.append(
        f"Main tree: {count_noun(len(slugs), 'node')}; named {len(named)}, unnamed {len(slugs) - len(named)} "
        "(unnamed ids are kept in guide.json)."
    )
    if priority:
        lines.append("")
        lines.append("Named passives (page priority order; the tree is noted when it is not the main tree):")
        for number, entry in enumerate(priority, 1):
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not name:
                report.priority_missing.append(entry.get("slug"))
                continue
            where = locations.get(entry.get("slug"))
            if where is None:
                report.priority_missing.append(f"{name} ({entry.get('slug')}) not in any tree of this tab")
            kind = entry.get("type") or "?"
            place = f"; in {where}" if where and where != "main tree" else ""
            lines.append(f"{number}. {name} ({kind.lower().replace('_', ' ')}{place}, `{entry.get('slug')}`)")
    for label, key in (("Weapon set 1", "set1Tree"), ("Weapon set 2", "set2Tree"), ("Weapon set 3", "set3Tree")):
        block = tree.get(key)
        if not isinstance(block, dict) or block.get("selectedSlugs") is None:
            lines.append("")
            lines.append(f"{label}: not set.")
            continue
        nodes = block.get("selectedSlugs") or []
        named_here = [s for s in nodes if names.passive(s)]
        report.unnamed_nodes_total += len(nodes) - len(named_here)
        lines.append("")
        lines.append(
            f"{label}: {count_noun(len(nodes), 'node')}; named {len(named_here)}, unnamed {len(nodes) - len(named_here)}."
        )
    asc = tree.get("ascendancyTree")
    if isinstance(asc, dict) and asc.get("selectedSlugs") is not None:
        nodes = asc.get("selectedSlugs") or []
        named_here = [s for s in nodes if names.passive(s)]
        report.unnamed_nodes_total += len(nodes) - len(named_here)
        lines.append("")
        lines.append(
            f"Ascendancy: {count_noun(len(nodes), 'node')}; named {len(named_here)}, unnamed {len(nodes) - len(named_here)}."
        )
        asc_priority = [e for e in asc.get("priorityList") or [] if isinstance(e, dict) and e.get("name")]
        if asc_priority:
            lines.append("Named ascendancy passives (page priority order):")
            for number, entry in enumerate(asc_priority, 1):
                lines.append(f"{number}. {entry['name']} ({(entry.get('type') or '?').lower().replace('_', ' ')}, `{entry.get('slug')}`)")
        for mastery in asc.get("masteries") or []:
            if isinstance(mastery, dict):
                lines.append(f"- Mastery {mastery.get('setId')}: `{mastery.get('nodeSlug')}`")
    attrs = tree.get("attributeNodes") or []
    if attrs:
        counts = Counter(a.get("attribute") for a in attrs if isinstance(a, dict))
        lines.append("")
        lines.append(
            "Attribute nodes: "
            + ", ".join(f"{STAT_LABELS.get(k, k)} {v}" for k, v in counts.items())
            + " (ids in guide.json)."
        )
    choices = tree.get("choiceNodes") or []
    for choice in choices:
        if isinstance(choice, dict):
            lines.append(f"- Choice at `{choice.get('nodeSlug')}`: `{choice.get('optionSlug')}`")
    jewels = tree.get("jewels") or []
    if jewels:
        lines.append("")
        lines.append(f"Jewels ({len(jewels)}):")
        for jewel in jewels:
            if not isinstance(jewel, dict):
                continue
            prefixes = ", ".join(f"`{p}`" for p in jewel.get("prefixSlugs") or [])
            suffixes = ", ".join(f"`{s}`" for s in jewel.get("suffixSlugs") or [])
            affixes = "; ".join(x for x in (prefixes, suffixes) if x) or "no affixes listed"
            lines.append(
                f"- `{jewel.get('jewelSlug')}` at `{jewel.get('nodeSlug')}`: {affixes}. "
                + trade_link(jewel)
            )
    return "\n".join(lines)


# Rich-text fields rendered by their own section, not as widget notes.
WIDGET_FIELDS_RENDERED_ELSEWHERE = frozenset({"simplifiedContent", "strengths", "weaknesses", "optionalSubTitleV2"})
WIDGET_NOTE_LABELS = {
    "descriptionPoeEquipment": "Equipment notes",
    "descriptionPoeSkillGems": "Skill gem notes",
    "descriptionPoe2PassiveTree": "Passive tree notes",
    "descriptionPoe2AtlasTree": "Atlas tree notes",
    "descriptionPoeSquire": "Squire notes",
    "descriptionPoe2QuestRewards": "Quest rewards notes",
}


def widget_label(field):
    if field in WIDGET_NOTE_LABELS:
        return WIDGET_NOTE_LABELS[field]
    if field.startswith("subTitle"):
        return "Subtitle"
    if field.startswith("description"):
        return "Description"
    return field


def widget_notes(widget, renderer):
    """Every other rich-text field on a page widget, as (label, markdown) pairs."""
    notes = []
    data = widget.get("data") if isinstance(widget, dict) else None
    if not isinstance(data, dict):
        return notes
    for field, value in data.items():
        if field in WIDGET_FIELDS_RENDERED_ELSEWHERE:
            continue
        root = lexical_root(value)
        if root is None:
            continue
        body = renderer.document(root, base_level=2).strip()
        if body:
            notes.append((widget_label(field), body))
    return notes


# ---------------------------------------------------------------- quest rewards

def quest_reward_entries(guide):
    """Quest reward entries from guide.json data.questRewards, in page order. Empty if absent."""
    data = guide.get("data") if isinstance(guide, dict) else None
    block = data.get("questRewards") if isinstance(data, dict) else None
    quests = block.get("quests") if isinstance(block, dict) else None
    if not isinstance(quests, list):
        return []
    return [e for e in quests if isinstance(e, dict) and isinstance(e.get("quest"), dict)]


def act_numbers(text):
    """Acts named by text: 'Act 3' -> {3}; 'Act 5/6' -> {5, 6}; 'Lvl 75' -> set()."""
    if not isinstance(text, str):
        return set()
    match = re.match(r"\s*Act (\d+)(?:/(\d+))?\b", text)
    return {int(g) for g in match.groups() if g} if match else set()


def match_quests(tabs, entries):
    """Set tab['quests'] to the entries whose act the tab covers. Return entries no act tab covers."""
    covered = set()
    for tab in tabs:
        acts = act_numbers(tab["title"])
        tab["quests"] = [e for e in entries if act_numbers(e["quest"].get("act")) & acts]
        covered |= acts
    return [e for e in entries if not (act_numbers(e["quest"].get("act")) & covered)]


def quest_reward_lines(entries):
    lines = []
    for entry in entries:
        quest = entry["quest"]
        reward = entry.get("reward") if isinstance(entry.get("reward"), dict) else {}
        name = quest.get("name") or "(unnamed quest)"
        place = f", {quest['area']}" if quest.get("area") else ""
        text = (
            reward.get("bakedDescription")
            or ", ".join(str(m) for m in reward.get("modifiers") or [])
            or reward.get("name")
            or "no reward text in the page data"
        )
        lines.append(f"- {name}{place}: {str(text).rstrip('.')}.")
    return "\n".join(lines)


def quest_choice_note(entries):
    multi = [e["quest"].get("name") or "(unnamed quest)" for e in entries if len(e["quest"].get("rewards") or []) > 1]
    if multi:
        return "Reward choice: the data lists more than one reward for: " + ", ".join(multi) + "."
    return "Reward choice: the data names no choice between rewards. Each quest lists one reward."


def quest_section(entries, heading="## Quest rewards"):
    return "\n".join([
        heading,
        "",
        "Source: guide.json, questRewards. Matched to the act named by each quest.",
        "",
        quest_reward_lines(entries),
        "",
        quest_choice_note(entries),
    ])


def render_tab_file(tab, report, names, renderer):
    variant = tab["variant"]
    text = renderer.document(lexical_root(tab["entry"].get("description")), base_level=1)
    # Sections first: they fill in the counts reported on the counts line.
    equipment = render_equipment(tab, report, renderer)
    gems = render_gems(tab, report, names)
    passives = render_passives(tab, report, names)
    note_blocks = [f"### {label}\n\n{body}" for label, body in tab["notes"]]
    if note_blocks:
        passives = passives + "\n\n## Notes from the tab's widgets\n\n" + "\n\n".join(note_blocks)
    count_line = (
        f"Counts: equipment {report.items} · skill gems {report.gems} · supports {report.supports} · "
        f"main tree nodes {report.main_nodes} (named {report.main_named}, unnamed {report.main_unnamed})."
    )
    parts = [
        f"# {tab['index']:02d}. {tab['title']}",
        "",
        f"Source: guide.json, build variant `{variant.get('id')}`.",
        "",
        count_line,
        "",
        "## Tab text",
        "",
        text.strip() or "_(no tab text in the saved page)_",
        "",
        *([quest_section(tab["quests"]), ""] if tab.get("quests") else []),
        equipment,
        "",
        gems,
        "",
        passives,
        "",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------- overview

def render_overview(doc, tabs, filenames, renderer, orphans=(), unmatched_quests=()):
    author = doc.get("author") or {}
    featured = doc.get("featured") or {}
    slug = featured.get("slug")
    source = f"{SITE}/poe-2/builds/{slug}" if slug else "(not stored: page has no featured slug)"
    lines = [
        f"# {(doc.get('data') or {}).get('name') or doc.get('slugifiedName')}",
        "",
        f"- Source page: {source}",
        f"- Author: {author.get('name') or '?'}",
    ]
    links = [f"{(l.get('network') or {}).get('id')}: {l.get('url')}" for l in author.get("links") or [] if isinstance(l, dict)]
    if links:
        lines.append("- Author links: " + "; ".join(links))
    lines.append(f"- Status: {doc.get('status')} (version {doc.get('version')})")
    lines.append(f"- Created: {doc.get('createdAt')}; first published: {doc.get('firstPublishedAt')}")
    lines.append(f"- Last updated: {doc.get('updatedAt')}")
    lines.append("")
    lines.append("## Tabs")
    lines.append("")
    for tab, filename in zip(tabs, filenames):
        lines.append(f"{tab['index']}. {tab['title']} — [{filename}]({filename})")
    lines.append("")
    rendered_sections = []
    unrendered = Counter()
    for node in doc.get("content") or []:
        data = node.get("data") if isinstance(node, dict) else None
        if not isinstance(data, dict):
            continue
        if "simplifiedContent" in data:
            body = renderer.document(lexical_root(data["simplifiedContent"]), base_level=1)
            subtitle = renderer.document(lexical_root(data.get("optionalSubTitleV2")), base_level=1).strip()
            if subtitle:
                body = subtitle + "\n\n" + body
            rendered_sections.append((data.get("title") or node.get("__typename"), body))
        elif "strengths" in data or "weaknesses" in data:
            body = []
            for label, key in (("Strengths", "strengths"), ("Weaknesses", "weaknesses")):
                part = renderer.document(lexical_root(data.get(key)), base_level=2)
                body.append(f"### {label}\n\n{part}".rstrip())
            rendered_sections.append((data.get("title") or "Strengths and Weaknesses", "\n\n".join(body)))
        elif data.get("videoUrl"):
            rendered_sections.append((data.get("title") or "Video", data["videoUrl"]))
        elif (
            node.get("__typename") not in PER_TAB_OR_STRUCTURAL
            and node.get("__typename") != COMMENTS_TYPENAME
            and not widget_notes(node, renderer)
        ):
            unrendered[node.get("__typename")] += 1
    for title, body in rendered_sections:
        lines.append(f"## {title}")
        lines.append("")
        lines.append(body.strip() or "_(empty)_")
        lines.append("")
    if orphans:
        lines.append("## Widgets not assigned to a tab")
        lines.append("")
        lines.append("These notes sit in widgets that no build variant lists. Kept here so no text is lost.")
        lines.append("")
        for title, typename, notes in orphans:
            for label, body in notes:
                lines.append(f"### {title}: {label} ({typename})")
                lines.append("")
                lines.append(body)
                lines.append("")
    if unmatched_quests:
        lines.append(quest_section(unmatched_quests, "## Quest rewards not matched to a tab"))
        lines.append("")
    lines.append("## FAQ")
    lines.append("")
    lines.append("No FAQ section exists in the saved page.")
    lines.append("")
    lines.append("## Not stored")
    lines.append("")
    lines.append("- Reader comments (out of scope).")
    lines.append("- Viewer, tracking and account data (removed from guide.json).")
    return "\n".join(lines) + "\n", unrendered


# ---------------------------------------------------------------- orchestration

def find_missing_text(guide, files):
    """Return (number of distinct text runs, runs absent from the markdown files).

    Checked against the markdown only: guide.json holds every run, so checking
    against it would prove nothing.
    """
    runs = list(dict.fromkeys(text_leaves(guide, [])))
    markdown = "\n".join(text for name, text in files.items() if name != "guide.json")
    return runs, [run for run in runs if run not in markdown]


def build(html_path):
    """Return (files, summary_lines). Raises Refusal before anything is written."""
    html = Path(html_path).read_text(encoding="utf-8")
    source = extract_state_source(html)
    state, undefined_count = parse_state(source)
    location, doc = find_guide_document(state)
    tabs = read_tabs(doc)
    variants = [t["variant"] for t in tabs]

    names = collect_names(doc, variants)

    comments_removed = redact_comments(doc.get("content") or [])
    dropped = Counter()
    guide = redact(doc, dropped)

    tab_file_names = [f"{t['index']:02d}-{slugify(t['title'])}.md" for t in tabs]
    renderer = LexicalRenderer()
    widgets = {n.get("id"): n for n in guide.get("content") or [] if isinstance(n, dict)}
    owned = set()
    for tab in tabs:
        tab["notes"] = []
        for widget_id in tab["entry"].get("childrenIds") or []:
            owned.add(widget_id)
            if widget_id in widgets:
                tab["notes"].extend(widget_notes(widgets[widget_id], renderer))
    orphans = []
    for widget_id, widget in widgets.items():
        if widget_id in owned:
            continue
        notes = widget_notes(widget, renderer)
        if notes:
            orphans.append((widget.get("data", {}).get("title") or "(untitled)", widget.get("__typename"), notes))
    quest_entries = quest_reward_entries(guide)
    unmatched_quests = match_quests(tabs, quest_entries)
    overview, unrendered = render_overview(guide, tabs, tab_file_names, renderer, orphans, unmatched_quests)

    reports = []
    tab_texts = {}
    for tab, filename in zip(tabs, tab_file_names):
        report = TabReport(tab)
        tab_texts[filename] = render_tab_file(tab, report, names, renderer)
        reports.append(report)

    files = {"guide.json": json.dumps(guide, ensure_ascii=False, indent=2) + "\n", "overview.md": overview}
    files.update(tab_texts)

    coverage_source, missing = find_missing_text(guide, files)

    summary = {
        "location": location,
        "undefined_converted": undefined_count,
        "comment_widgets_removed": comments_removed,
        "redacted": dict(dropped),
        "tabs": tabs,
        "reports": reports,
        "unknown": dict(renderer.unknown),
        "orphan_notes": [title for title, _, _ in orphans],
        "unrendered": dict(unrendered),
        "passive_conflicts": names.passive_conflicts,
        "text_runs": len(coverage_source),
        "text_missing": missing,
        "tab_files": tab_file_names,
        "quests": len(quest_entries),
        "quests_unmatched": len(unmatched_quests),
    }
    return files, summary


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "tab"


def summary_lines(summary):
    lines = [f"Found guide document at {summary['location']}."]
    lines.append(f"Tabs found: {len(summary['tabs'])}")
    for report in summary["reports"]:
        lines.append(
            f"  {report.title}: items {report.items}, gems {report.gems}, supports {report.supports}, "
            f"main tree nodes {report.main_nodes} (named {report.main_named}, unnamed {report.main_unnamed})"
        )
    if summary["quests"]:
        lines.append(
            f"Quest rewards: {summary['quests']} quests, {summary['quests'] - summary['quests_unmatched']} matched to act tabs"
            f", {summary['quests_unmatched']} in overview.md"
        )
    named_total = sum(r.main_named for r in summary["reports"])
    unnamed_total = sum(r.unnamed_nodes_total for r in summary["reports"])
    lines.append(f"Passives named (main trees): {named_total}; unnamed ids across all trees: {unnamed_total}")
    if summary["undefined_converted"]:
        lines.append(f"Converted {summary['undefined_converted']} bare undefined values to null.")
    if summary["comment_widgets_removed"]:
        lines.append(f"Removed {summary['comment_widgets_removed']} reader-comment widget(s).")
    if summary["redacted"]:
        lines.append("Removed viewer/tracking keys: " + ", ".join(f"{k} x{v}" for k, v in sorted(summary["redacted"].items())))
    if summary["unknown"]:
        lines.append("Unrecognized rich-text node types (text kept): " + ", ".join(f"{k} x{v}" for k, v in summary["unknown"].items()))
    if summary["unrendered"]:
        lines.append("Widgets without a markdown rendering: " + ", ".join(f"{k} x{v}" for k, v in sorted(summary["unrendered"].items())))
    if summary["orphan_notes"]:
        lines.append("Widgets with notes not assigned to a tab (kept in overview.md): " + ", ".join(summary["orphan_notes"]))
    if summary["passive_conflicts"]:
        lines.append("Passive names with conflicting sources (left unnamed): " + ", ".join(summary["passive_conflicts"]))
    for report in summary["reports"]:
        for note in report.priority_missing:
            lines.append(f"  note [{report.title}]: priority passive without a name or not in tree: {note}")
    lines.append(f"Text runs checked against output: {summary['text_runs']}; missing: {len(summary['text_missing'])}")
    for leaf in summary["text_missing"][:20]:
        lines.append(f"  MISSING TEXT: {leaf[:100]}")
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("saved_html", help="page saved as 'Webpage, HTML Only'")
    parser.add_argument("--out", required=True, help="new output directory (must not exist)")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    if out_dir.exists():
        print(f"refused: output directory already exists: {out_dir} (raw sources are immutable)", file=sys.stderr)
        return 1
    try:
        files, summary = build(args.saved_html)
    except Refusal as exc:
        print(f"refused: {exc}. Nothing was written.", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"refused: cannot read {args.saved_html}: {exc}. Nothing was written.", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True)
    for name, content in files.items():
        (out_dir / name).write_text(content, encoding="utf-8")
    for line in summary_lines(summary):
        print(line)
    print(f"Wrote {len(files)} files to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
