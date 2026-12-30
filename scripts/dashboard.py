#!/usr/bin/env python3
"""Optional local dashboard for the active Character: leveling, saved trade searches, prices and budget.

Usage (run from anywhere; paths are resolved from this file):

    python3 scripts/dashboard.py serve [--port 8765] [--no-browser]
    python3 scripts/dashboard.py save-search --name TEXT --summary TEXT --link URL [--league NAME] [--date YYYY-MM-DD]
    python3 scripts/dashboard.py watch-add NAME [NAME...] [--category CATEGORY] [--source stage|question]
    python3 scripts/dashboard.py watch-remove NAME
    python3 scripts/dashboard.py gems-check FILE
    python3 scripts/dashboard.py gems-save FILE

serve binds 127.0.0.1 only and always prints its URL. It tries to open a browser, and it never
depends on that working. The page and the commands read and write the same files the assistant uses:

    local/characters/ACTIVE.md, <slug>.md   level, league, currency on hand, Gems table
    local/wiki/builds/<guide>.gems.json      Stage Gem List, one per Build Guide (built by the assistant)
    local/trade/searches.json                Saved Searches
    local/prices/watchlist.json              Price Watchlist
    local/cache/prices/                      poe.ninja cache (scripts/prices.py)

Every write commits only the files it changed, in local/ (its own git repository, no remote).
Nothing is pushed. Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prices  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
LOCAL_DIR = REPO_ROOT / "local"
WEB_DIR = Path(__file__).resolve().parent / "dashboard_web"
DEFAULT_PORT = 8765
SCHEMA = 1
TRADE_PREFIX = "https://pathofexile2.com/trade/search/poe2/"
# Stage ladder from skill/poe2/references/query.md, section 1a. Keep the ids equal to the tab file names.
STAGES = (
    ("act-1", "Act 1", 1),
    ("act-2", "Act 2", 14),
    ("act-3", "Act 3", 28),
    ("act-4", "Act 4", 40),
    ("act-5-6", "Act 5/6", 50),
    ("lvl-75", "Lvl 75", 75),
    ("lvl-80", "Lvl 80", 80),
    ("update-85", "85 Update", 85),
    ("update-90", "90 Update", 90),
)
STAGE_IDS = {stage[0] for stage in STAGES}
CURRENCIES = ("divine", "exalted", "chaos")
KINDS = ("skill", "support")
WATCH_SOURCES = ("stage", "question")
PLACEHOLDERS = {"", "unknown", "none", "-"}
LEVEL_MAX = 100
GEM_LEVEL_MAX = 40
MAX_BODY = 64 * 1024
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
GIT_IDENT = ["-c", "user.name=poe2-assistant local", "-c", "user.email=local@poe2-assistant.invalid"]
NO_CHARACTER = "No active Character. Tell the assistant about your character."
LOCAL_MISSING = "local/ does not exist. Run: python3 scripts/local_store.py init"
WRITE_LOCK = threading.Lock()
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
}


class DashboardError(Exception):
    """A failure with a message for the player. status is the HTTP status the page gets."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- files and git

def today() -> str:
    return time.strftime("%Y-%m-%d")


def write_text(path: Path, text: str) -> None:
    """Replace a file in one step. Creates parent folders."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def commit_paths(local: Path, paths: list, message: str) -> str:
    """Commit only the given paths inside local/. Returns a short status line."""
    if not (local / ".git").exists():
        return "not committed: local/ is not a git repository (run scripts/local_store.py init)"
    rels = [str(path.relative_to(local)) for path in paths]
    base = ["git", "-C", str(local)]
    subprocess.run([*base, "add", "--", *rels], check=True, capture_output=True)
    staged = subprocess.run([*base, "diff", "--cached", "--quiet", "--", *rels])
    if staged.returncode == 0:
        return "no change"
    has_identity = all(subprocess.run([*base, "config", key], capture_output=True).returncode == 0
                       for key in ("user.name", "user.email"))
    ident = [] if has_identity else GIT_IDENT
    subprocess.run(["git", *ident, "-C", str(local), "commit", "-q", "-m", message, "--", *rels],
                   check=True, capture_output=True)
    return "committed"


def clean_line(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", text).strip()[:limit]


# ---------------------------------------------------------------- Character file

FM_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):(.*)$")


def frontmatter_range(lines: list):
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return 1, index
    return None


def split_value(raw: str):
    """'12   # note' -> ('12', '# note'). The comment is kept when the value is written."""
    match = re.match(r"^(.*?)(?:\s+(#.*))?\s*$", raw)
    return match.group(1).strip(), (match.group(2) or "")


def read_frontmatter(text: str) -> dict:
    lines = text.split("\n")
    span = frontmatter_range(lines)
    values = {}
    if span:
        for line in lines[span[0]:span[1]]:
            match = FM_KEY.match(line)
            if match:
                values[match.group(1)] = split_value(match.group(2))[0]
    return values


def set_frontmatter(text: str, updates: dict) -> str:
    lines = text.split("\n")
    span = frontmatter_range(lines)
    if span is None:
        raise DashboardError("the Character file has no frontmatter block", 409)
    start, end = span
    seen = set()
    for index in range(start, end):
        match = FM_KEY.match(lines[index])
        if match and match.group(1) in updates:
            key = match.group(1)
            comment = split_value(match.group(2))[1]
            lines[index] = f"{key}: {updates[key]}" + (f"  {comment}" if comment else "")
            seen.add(key)
    for key, value in updates.items():
        if key not in seen:
            lines.insert(end, f"{key}: {value}")
            end += 1
    return "\n".join(lines)


def section_range(lines: list, title: str):
    """(header index, end index) of a '## title' section, or None."""
    for index, line in enumerate(lines):
        if line.rstrip() == f"## {title}":
            end = len(lines)
            for later in range(index + 1, len(lines)):
                if lines[later].startswith("## "):
                    end = later
                    break
            return index, end
    return None


def table_range(lines: list, start: int, end: int):
    for index in range(start, end):
        if lines[index].lstrip().startswith("|"):
            stop = index
            while stop < end and lines[stop].lstrip().startswith("|"):
                stop += 1
            return index, stop
    return None


def split_row(line: str) -> list:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [cell.strip() for cell in body.split("|")]


def is_separator(cells: list) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells if cell) and any(cells)


def parse_level(raw) -> int | None:
    value = str(raw or "").strip()
    return int(value) if value.isdigit() else None


def parse_amount(raw):
    value = str(raw or "").strip()
    if value.lower() in PLACEHOLDERS:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    if number < 0:
        return None
    return int(number) if number.is_integer() else number


def format_amount(value) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, float) and not value.is_integer():
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(int(value))


def clean(raw):
    value = str(raw or "").strip()
    return None if value.lower() in PLACEHOLDERS else value


def gem(name, kind, under, level, notes=""):
    return {"name": name, "kind": kind, "under": under, "level": level, "notes": notes}


def read_gems(text: str) -> list:
    """Gems from the '## Gems' table. Also reads the older layout with a Supports column."""
    lines = text.split("\n")
    section = section_range(lines, "Gems")
    if section is None:
        return []
    table = table_range(lines, *section)
    if table is None:
        return []
    header = [cell.lower() for cell in split_row(lines[table[0]])]

    def column(*names):
        for name in names:
            if name in header:
                return header.index(name)
        return None

    name_col = column("gem")
    if name_col is None:
        return []
    kind_col, under_col, level_col = column("kind"), column("under"), column("level")
    notes_col, supports_col = column("notes", "slot or setup"), column("supports")

    def cell(cells, index):
        return cells[index] if index is not None and index < len(cells) else ""

    gems = []
    for line in lines[table[0] + 1:table[1]]:
        cells = split_row(line)
        if is_separator(cells):
            continue
        name = cell(cells, name_col)
        if name.lower() in PLACEHOLDERS:
            continue
        level = parse_level(cell(cells, level_col))
        notes = cell(cells, notes_col)
        if supports_col is not None:
            gems.append(gem(name, "skill", "", level, notes))
            for support in cell(cells, supports_col).split(","):
                if support.strip().lower() not in PLACEHOLDERS:
                    gems.append(gem(support.strip(), "support", name, None))
        else:
            kind = cell(cells, kind_col).lower()
            under = cell(cells, under_col)
            gems.append(gem(name, kind if kind in KINDS else "skill",
                            "" if under in PLACEHOLDERS else under, level, notes))
    return gems


def clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).replace("|", "/").strip()


def render_gems(gems: list) -> list:
    lines = ["| Gem | Kind | Under | Level | Notes |", "|---|---|---|---|---|"]
    for item in gems:
        level = "unknown" if item["level"] is None else str(item["level"])
        cells = [clean_cell(item["name"]), item["kind"], clean_cell(item["under"]) or "-", level,
                 clean_cell(item.get("notes", ""))]
        lines.append("| " + " | ".join(cells) + " |")
    if not gems:
        lines.append("| none | - | - | - |  |")
    return lines


def replace_gems(text: str, gems: list) -> str:
    lines = text.split("\n")
    rendered = render_gems(gems)
    section = section_range(lines, "Gems")
    if section is None:
        return text.rstrip("\n") + "\n\n## Gems\n\n" + "\n".join(rendered) + "\n"
    table = table_range(lines, *section)
    if table is None:
        lines[section[0] + 1:section[0] + 1] = ["", *rendered]
    else:
        lines[table[0]:table[1]] = rendered
    return "\n".join(lines)


def active_slug(local: Path):
    path = local / "characters" / "ACTIVE.md"
    if not path.exists():
        return None
    match = re.search(r"^active:[ \t]*(\S+)", path.read_text(encoding="utf-8"), re.M)
    if not match or match.group(1) == "none":
        return None
    slug = match.group(1)
    if not SLUG_RE.match(slug):
        raise DashboardError("ACTIVE.md names a Character with an invalid file name", 409)
    return slug


def load_character(local: Path):
    slug = active_slug(local)
    if slug is None:
        return None
    path = local / "characters" / f"{slug}.md"
    if not path.exists():
        raise DashboardError(f"ACTIVE.md names {slug}, but characters/{slug}.md is missing", 409)
    text = path.read_text(encoding="utf-8")
    fields = read_frontmatter(text)
    return {
        "slug": slug,
        "name": clean(fields.get("name")) or slug,
        "level": parse_level(fields.get("level")),
        "league": clean(fields.get("league")),
        "build_guide": clean(fields.get("build_guide")),
        "currency": {name: parse_amount(fields.get(f"currency_{name}")) for name in CURRENCIES},
        "gems": read_gems(text),
        "text": text,
        "path": path,
    }


def save_character(local: Path, character: dict, text: str, message: str) -> str:
    if text == character["text"]:
        return "no change"
    write_text(character["path"], text)
    return commit_paths(local, [character["path"]], message)


# ---------------------------------------------------------------- stages and Stage Gem List

def stage_index(level):
    if level is None:
        return None
    index = None
    for position, (_, _, minimum) in enumerate(STAGES):
        if level >= minimum:
            index = position
    return index


def stage_json(index):
    if index is None:
        return None
    stage_id, label, minimum = STAGES[index]
    return {"id": stage_id, "label": label, "from_level": minimum}


def guide_slug(build_guide):
    """'local/wiki/builds/<slug>.md' -> '<slug>'. None when the path does not fit."""
    if not build_guide:
        return None
    rel = build_guide[len("local/"):] if build_guide.startswith("local/") else build_guide
    match = re.fullmatch(r"wiki/builds/([a-z0-9][a-z0-9-]*)\.md", rel)
    return match.group(1) if match else None


def gem_list_path(local: Path, slug: str) -> Path:
    return local / "wiki" / "builds" / f"{slug}.gems.json"


def valid_name(value) -> bool:
    return isinstance(value, str) and 1 <= len(value.strip()) <= 80 and "\n" not in value


def check_gem_list(obj) -> dict:
    """Validate a Stage Gem List and return its normalised form. Raises DashboardError."""
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA:
        raise DashboardError('gem list must be an object with "schema": 1')
    guide = obj.get("guide")
    if not isinstance(guide, str) or not SLUG_RE.match(guide):
        raise DashboardError('"guide" must be the Build Guide page slug, for example my-guide')
    stages = obj.get("stages")
    if not isinstance(stages, dict) or not stages:
        raise DashboardError('"stages" must be an object with at least one stage')
    out = {}
    for stage_id, body in stages.items():
        if stage_id not in STAGE_IDS:
            raise DashboardError(f"unknown stage id: {stage_id}")
        if not isinstance(body, dict) or not isinstance(body.get("skills"), list):
            raise DashboardError(f"stage {stage_id} needs a skills list")
        skills = []
        for skill in body["skills"]:
            if not isinstance(skill, dict) or not valid_name(skill.get("name")):
                raise DashboardError(f"stage {stage_id} has a skill without a name")
            supports = skill.get("supports", [])
            if not isinstance(supports, list) or not all(valid_name(item) for item in supports):
                raise DashboardError(f"skill {skill['name']!r} has a bad supports list")
            skills.append({"name": skill["name"].strip(), "supports": [item.strip() for item in supports]})
        out[stage_id] = skills
    return {
        "schema": SCHEMA,
        "guide": guide,
        "built": obj.get("built") if isinstance(obj.get("built"), str) else None,
        "source": obj.get("source") if isinstance(obj.get("source"), str) else None,
        "stages": out,
    }


def load_gem_list(local: Path, slug: str):
    """(status, data, error). status is missing, unreadable or ok."""
    path = gem_list_path(local, slug)
    if not path.exists():
        return "missing", None, None
    try:
        data = check_gem_list(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, DashboardError) as exc:
        return "unreadable", None, str(exc)
    if data["guide"] != slug:
        return "unreadable", None, f'"guide" is {data["guide"]!r}, expected {slug!r}'
    return "ok", data, None


# ---------------------------------------------------------------- stores: Saved Searches and watchlist

def searches_path(local: Path) -> Path:
    return local / "trade" / "searches.json"


def watchlist_path(local: Path) -> Path:
    return local / "prices" / "watchlist.json"


def read_store(path: Path, key: str) -> list:
    if not path.exists():
        return []
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise DashboardError(f"{path.name} is not valid JSON", 409)
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA or not isinstance(obj.get(key), list):
        raise DashboardError(f"{path.name} does not have the expected shape", 409)
    return obj[key]


def store_write(local: Path, path: Path, key: str, items: list, message: str) -> str:
    write_json(path, {"schema": SCHEMA, key: items})
    return commit_paths(local, [path], message)


def add_search(local: Path, character: str, name: str, summary: str, link: str, league: str,
               date: str | None = None):
    name, summary, league = clean_line(name, 120), clean_line(summary, 200), clean_line(league, 80)
    if not name or not league:
        raise DashboardError("a Saved Search needs a name and a league")
    if not link.startswith(TRADE_PREFIX) or any(ch.isspace() for ch in link) or len(link) > 2000:
        raise DashboardError(f"the link must start with {TRADE_PREFIX} and have no spaces")
    created = date or today()
    record = {
        "id": f"{created}-{uuid.uuid4().hex[:8]}", "created": created, "character": character,
        "name": name, "summary": summary, "league": league, "link": link,
    }
    with WRITE_LOCK:
        items = read_store(searches_path(local), "searches")
        items.append(record)
        status = store_write(local, searches_path(local), "searches", items,
                             f"trade: save search {name}")
    return record, status


def remove_search(local: Path, search_id: str) -> str:
    with WRITE_LOCK:
        items = read_store(searches_path(local), "searches")
        kept = [item for item in items if item.get("id") != search_id]
        if len(kept) == len(items):
            raise DashboardError("no Saved Search has that id", 404)
        return store_write(local, searches_path(local), "searches", kept,
                           f"trade: remove saved search {search_id}")


def add_watch(local: Path, character: str, names: list, category=None, source: str = "question"):
    if category is not None and category not in prices.EXCHANGE_CATEGORIES + prices.STASH_CATEGORIES:
        raise DashboardError(f"unknown price category: {category}")
    if source not in WATCH_SOURCES:
        raise DashboardError("source must be stage or question")
    results = []
    with WRITE_LOCK:
        items = read_store(watchlist_path(local), "items")
        for raw in names:
            name = clean_line(raw, 120)
            if not name:
                continue
            if any(item.get("character") == character and item.get("name", "").casefold() == name.casefold()
                   for item in items):
                results.append((name, "already listed"))
                continue
            items.append({"name": name, "category": category, "added": today(),
                          "character": character, "source": source})
            results.append((name, "added"))
        added = [name for name, state in results if state == "added"]
        status = "no change"
        if added:
            status = store_write(local, watchlist_path(local), "items", items,
                                 f"prices: watchlist add {', '.join(added)}")
    return results, status


def remove_watch(local: Path, character: str, name: str) -> str:
    with WRITE_LOCK:
        items = read_store(watchlist_path(local), "items")
        kept = [item for item in items
                if not (item.get("character") == character and item.get("name", "").casefold() == name.casefold())]
        if len(kept) == len(items):
            raise DashboardError("that name is not on the watchlist", 404)
        return store_write(local, watchlist_path(local), "items", kept, f"prices: watchlist remove {name}")


def gem_list_file_shape(data: dict) -> dict:
    """The normalised list written back in the same shape check_gem_list reads."""
    stages = {stage_id: {"skills": skills} for stage_id, skills in data["stages"].items()}
    return {"schema": SCHEMA, "guide": data["guide"], "built": data["built"], "source": data["source"],
            "stages": stages}


def save_gem_list(local: Path, obj) -> tuple:
    data = check_gem_list(obj)
    path = gem_list_path(local, data["guide"])
    with WRITE_LOCK:
        write_json(path, gem_list_file_shape(data))
        status = commit_paths(local, [path], f"wiki: stage gem list {data['guide']}")
    return data, path, status


# ---------------------------------------------------------------- page data

def gem_key(name: str, under: str | None) -> tuple:
    """Identity of a slotted gem. A support is one row per skill it sits in, so its key includes the skill."""
    skill = (under or "").strip()
    if skill.lower() in PLACEHOLDERS:
        skill = ""
    return name.strip().casefold(), skill.casefold()


def owned_map(character: dict) -> dict:
    return {gem_key(item["name"], item["under"]): item for item in character["gems"]}


def stage_view(character: dict, gem_list, index):
    """Rows for the current stage, look-ahead rows, and slotted gems the guide does not mention."""
    stages = gem_list["stages"] if gem_list else {}
    owned = owned_map(character)
    mentioned = set()
    for skills in stages.values():
        for skill in skills:
            mentioned.add(skill["name"].casefold())
            mentioned.update(name.casefold() for name in skill["supports"])

    def state(name, under=""):
        item = owned.get(gem_key(name, under))
        return {"name": name, "owned": item is not None, "level": item["level"] if item else None}

    def rows_for(stage_id):
        out = []
        for skill in stages.get(stage_id, []):
            row = state(skill["name"])
            row["supports"] = [state(name, skill["name"]) for name in skill["supports"]]
            out.append(row)
        return out

    rows, lookahead = [], []
    if index is not None and gem_list:
        rows = rows_for(STAGES[index][0])
        if index + 1 < len(STAGES):
            lookahead = rows_for(STAGES[index + 1][0])
    others = [
        {"name": item["name"], "kind": item["kind"], "under": item["under"], "level": item["level"]}
        for item in character["gems"] if item["name"].casefold() not in mentioned
    ]
    return rows, lookahead, others


def leveling_message(character: dict, index, status: str, error, slug, gem_list) -> str | None:
    if character["build_guide"] is None:
        return "No Build Guide is saved. Ask the assistant to save one."
    if slug is None:
        return "The Build Guide path in the Character file is not valid. Ask the assistant to fix it."
    if index is None:
        return "Set your level to see the stage."
    if status == "missing":
        return "The Stage Gem List is not built yet. Ask the assistant to build it."
    if status == "unreadable":
        return f"The Stage Gem List cannot be read: {error}. Ask the assistant to rebuild it."
    if not gem_list["stages"].get(STAGES[index][0]):
        return "The saved guide has no gem list for this stage."
    return None


def state_view(local: Path) -> dict:
    view = {"character": None, "message": None, "stage": None, "guide": None, "leveling_message": None,
            "rows": [], "lookahead": [], "other_gems": [], "searches": [], "watchlist": []}
    if not local.is_dir():
        view["message"] = LOCAL_MISSING
        return view
    character = load_character(local)
    if character is None:
        view["message"] = NO_CHARACTER
        return view
    slug = character["slug"]
    index = stage_index(character["level"])
    guide = guide_slug(character["build_guide"])
    status, gem_list, error = ("none", None, None)
    if guide:
        status, gem_list, error = load_gem_list(local, guide)
    empty = {"stages": {}}
    view["character"] = {
        "slug": slug, "name": character["name"], "level": character["level"],
        "league": character["league"], "build_guide": character["build_guide"],
        "currency": character["currency"],
    }
    view["stage"] = {
        "current": stage_json(index),
        "next": stage_json(index + 1) if index is not None and index + 1 < len(STAGES) else None,
    }
    view["guide"] = {"slug": guide, "gem_list": status}
    view["leveling_message"] = leveling_message(character, index, status, error, guide, gem_list or empty)
    view["rows"], view["lookahead"], view["other_gems"] = stage_view(character, gem_list, index)

    searches = [item for item in read_store(searches_path(local), "searches") if item.get("character") == slug]
    searches.sort(key=lambda item: (item.get("created", ""), item.get("id", "")), reverse=True)
    view["searches"] = [dict(item, openable=str(item.get("link", "")).startswith(TRADE_PREFIX))
                        for item in searches]
    view["watchlist"] = [
        {"name": item.get("name"), "category": item.get("category"), "added": item.get("added")}
        for item in read_store(watchlist_path(local), "items") if item.get("character") == slug
    ]
    return view


def no_fetch(url):
    raise prices.PricesError("cache only: the page does not fetch prices")


def load_category(client, league: str, category: str, refresh: bool):
    """(record, error). Cache only unless refresh is True."""
    if refresh:
        try:
            return client.category(league, category, refresh=True), None
        except prices.PricesError as exc:
            return None, str(exc)
    # The cache file is read directly so the page never starts a network request.
    record = client._read(client.cache_dir / prices._slug(league) / f"{category}.json")
    if record is not None:
        record["source"] = "cache"
    return record, None


def affordability(on_hand: dict, rates, price_divine: float):
    if all(value is None for value in on_hand.values()):
        return None, "Set currency on hand to check."
    if not rates or rates["exalted"] <= 0 or rates["chaos"] <= 0:
        return None, "No rates cached. Press refresh."
    total = (on_hand["divine"] or 0) + (on_hand["exalted"] or 0) / rates["exalted"] \
        + (on_hand["chaos"] or 0) / rates["chaos"]
    return total >= price_divine, f"{total:.2f} divine on hand."


def lookup_price(name: str, category, load, now: float, refresh: bool, on_hand: dict, rates):
    row = {"name": name, "category": category, "status": "not found", "note": None, "values": None}
    errors, loaded_any, found = [], False, None
    for cat in (category,) if category else prices.SEARCH_ORDER:
        record, error = load(cat)
        if error:
            errors.append(error)
        if record is None:
            continue
        loaded_any = True
        matches = prices.match_rows(record["rows"], name)
        if matches:
            found = (record, matches[0])
            break
    if found:
        record, matched = found
        info = prices.row_record(matched, record, now)
        row.update(status="ok", matched=info["name"], values=info["values"], listings=info["listings"],
                   thin=info["thin"], fetched_at=info["fetched_at"], age=prices.describe_age(info["age_seconds"]),
                   stale=info["stale_warning"], fetch_error=info["fetch_error"], source=record.get("source"))
        row["affordable"], row["note"] = affordability(on_hand, rates, info["values"]["divine"])
    elif not loaded_any:
        row["status"] = "error" if refresh and errors else "not cached"
        row["note"] = errors[0] if errors else "No cached price. Press refresh."
    else:
        row["note"] = "Not in poe.ninja data for the categories searched."
    return row


def prices_view(local: Path, refresh: bool = False, fetch=None, delay=prices.DELAY_SECONDS) -> dict:
    view = {"league": None, "message": None, "currency": None, "rates": None, "items": [], "refreshed": refresh}
    character = load_character(local) if local.is_dir() else None
    if character is None:
        view["message"] = NO_CHARACTER if local.is_dir() else LOCAL_MISSING
        return view
    league = character["league"]
    view["league"] = league
    view["currency"] = character["currency"]
    if not league:
        view["message"] = "League is not set. Tell the assistant your league."
        return view
    watch = [item for item in read_store(watchlist_path(local), "items") if item.get("character") == character["slug"]]
    client = prices.Client(cache_dir=local / "cache" / "prices",
                           fetch=fetch or (prices.http_get_json if refresh else no_fetch), delay=delay)
    now = time.time()
    loaded = {}

    def load(category):
        if category not in loaded:
            loaded[category] = load_category(client, league, category, refresh)
        return loaded[category]

    currency_record, _ = load("Currency")
    rates = currency_record["core"] if currency_record else None
    if currency_record:
        view["rates"] = {"exalted": rates["exalted"], "chaos": rates["chaos"],
                         "fetched_at": prices.utc_iso(currency_record["fetched_at"]),
                         "age": prices.describe_age(now - currency_record["fetched_at"])}
    view["items"] = [
        lookup_price(item["name"], item.get("category"), load, now, refresh, character["currency"], rates)
        for item in watch
    ]
    return view


def route_level(local: Path, body: dict, fetch) -> dict:
    level = whole_number(body.get("level"), 1, LEVEL_MAX, "level")
    with WRITE_LOCK:
        character = require_character(local)
        text = set_frontmatter(character["text"], {
            "level": "unknown" if level is None else str(level), "updated": today()})
        status = save_character(local, character, text, f"character: {character['slug']} update")
    return dict(state_view(local), commit=status)


def route_currency(local: Path, body: dict, fetch) -> dict:
    amounts = {name: amount(body.get(name), name) for name in CURRENCIES}
    with WRITE_LOCK:
        character = require_character(local)
        updates = {f"currency_{name}": format_amount(value) for name, value in amounts.items()}
        updates["updated"] = today()
        text = set_frontmatter(character["text"], updates)
        status = save_character(local, character, text, f"character: {character['slug']} update")
    return dict(state_view(local), commit=status)


def route_gem(local: Path, body: dict, fetch) -> dict:
    name = str(body.get("name", "")).strip()
    if not valid_name(name):
        raise DashboardError("gem name is missing or too long")
    kind = body.get("kind") if body.get("kind") in KINDS else "skill"
    under = clean_line(str(body.get("under") or ""), 80)
    slotted = bool(body.get("slotted"))
    level = whole_number(body.get("level"), 1, GEM_LEVEL_MAX, "gem level")
    with WRITE_LOCK:
        character = require_character(local)
        gems = list(character["gems"])
        key = gem_key(name, under)
        if slotted:
            existing = [item for item in gems if gem_key(item["name"], item["under"]) == key]
            if existing:
                existing[0]["level"] = level
            else:
                gems.append(gem(name, kind, under, level))
        else:
            gems = [item for item in gems if gem_key(item["name"], item["under"]) != key]
        text = replace_gems(character["text"], gems)
        text = set_frontmatter(text, {"updated": today()})
        status = save_character(local, character, text, f"character: {character['slug']} update")
    return dict(state_view(local), commit=status)


def route_search_remove(local: Path, body: dict, fetch) -> dict:
    search_id = str(body.get("id", ""))
    if not search_id:
        raise DashboardError("id is missing")
    status = remove_search(local, search_id)
    return dict(state_view(local), commit=status)


def route_watch_remove(local: Path, body: dict, fetch) -> dict:
    name = str(body.get("name", "")).strip()
    character = require_character(local)
    status = remove_watch(local, character["slug"], name)
    return dict(state_view(local), commit=status)


def route_prices_refresh(local: Path, body: dict, fetch) -> dict:
    return prices_view(local, refresh=True, fetch=fetch)


def require_character(local: Path) -> dict:
    character = load_character(local) if local.is_dir() else None
    if character is None:
        raise DashboardError(NO_CHARACTER, 409)
    return character


def whole_number(value, low: int, high: int, label: str):
    if value is None or value == "":
        return None
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise DashboardError(f"{label} must be a whole number from {low} to {high}")
    return value


def amount(value, label: str):
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            raise DashboardError(f"{label} must be a number")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or not 0 <= value <= 1e6:
        raise DashboardError(f"{label} must be a number from 0 to 1000000")
    return int(value) if float(value).is_integer() else round(float(value), 2)


ROUTES = {
    "/api/character/level": route_level,
    "/api/character/currency": route_currency,
    "/api/gem": route_gem,
    "/api/trade/remove": route_search_remove,
    "/api/watchlist/remove": route_watch_remove,
    "/api/prices/refresh": route_prices_refresh,
}


# ---------------------------------------------------------------- HTTP server

class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, local: Path = LOCAL_DIR, fetch=None):
        super().__init__(address, DashboardHandler)
        self.local = Path(local)
        self.fetch = fetch
        port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "poe2-dashboard"

    def log_message(self, format, *args):  # keep the terminal quiet
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        if self.headers.get("Host", "") in self.server.hosts:
            return True
        self._json(403, {"error": "host not allowed"})
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        try:
            if path in STATIC_FILES:
                name, content_type = STATIC_FILES[path]
                self._send(200, (WEB_DIR / name).read_bytes(), content_type)
            elif path == "/api/state":
                self._json(200, state_view(self.server.local))
            elif path == "/api/prices":
                self._json(200, prices_view(self.server.local, refresh=False))
            else:
                self._json(404, {"error": "not found"})
        except DashboardError as exc:
            self._json(exc.status, {"error": str(exc)})

    def do_POST(self):
        if not self._host_ok():
            return
        path = urlsplit(self.path).path
        if path not in ROUTES:
            self._json(404, {"error": "not found"})
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self._json(415, {"error": "send application/json"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._json(413, {"error": "request too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._json(400, {"error": "body must be a JSON object"})
            return
        try:
            payload = ROUTES[path](self.server.local, body, self.server.fetch)
            self._json(200, payload)
        except DashboardError as exc:
            self._json(exc.status, {"error": str(exc)})


# ---------------------------------------------------------------- command line

def active_character_or_exit(local: Path, err):
    try:
        character = load_character(local)
    except DashboardError as exc:
        print(f"error: {exc}", file=err)
        return None
    if character is None:
        print("error: no active Character. Tell the assistant about your character.", file=err)
    return character


def cmd_serve(args, out, err) -> int:
    try:
        server = DashboardServer(("127.0.0.1", args.port), LOCAL_DIR)
    except OSError as exc:
        print(f"error: cannot listen on 127.0.0.1:{args.port}: {exc}. Is the dashboard already running?", file=err)
        return 1
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Dashboard: {url}", file=out, flush=True)
    print("In WSL, open this link in your Windows browser. Press Ctrl+C to stop.", file=out, flush=True)
    if not args.no_browser:
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if not opened:
            print("No browser opened. Open the link above.", file=out, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_save_search(args, out, err) -> int:
    character = active_character_or_exit(LOCAL_DIR, err)
    if character is None:
        return 2
    league = args.league or character["league"]
    if not league:
        print("error: league is not set. Pass --league or set league in the Character file.", file=err)
        return 2
    try:
        record, status = add_search(LOCAL_DIR, character["slug"], args.name, args.summary, args.link,
                                    league, args.date)
    except DashboardError as exc:
        print(f"error: {exc}", file=err)
        return 2
    print(f"saved {record['id']}: {record['name']} ({status})", file=out)
    return 0


def cmd_watch_add(args, out, err) -> int:
    character = active_character_or_exit(LOCAL_DIR, err)
    if character is None:
        return 2
    try:
        results, status = add_watch(LOCAL_DIR, character["slug"], args.names, args.category, args.source)
    except DashboardError as exc:
        print(f"error: {exc}", file=err)
        return 2
    for name, state in results:
        print(f"{name}: {state}", file=out)
    print(status, file=out)
    return 0


def cmd_watch_remove(args, out, err) -> int:
    character = active_character_or_exit(LOCAL_DIR, err)
    if character is None:
        return 2
    try:
        status = remove_watch(LOCAL_DIR, character["slug"], args.name)
    except DashboardError as exc:
        print(f"error: {exc}", file=err)
        return 2
    print(f"removed {args.name} ({status})", file=out)
    return 0


def read_json_file(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def cmd_gems_check(args, out, err) -> int:
    try:
        data = check_gem_list(read_json_file(args.file))
    except (OSError, ValueError, DashboardError) as exc:
        print(f"error: {exc}", file=err)
        return 2
    skills = sum(len(items) for items in data["stages"].values())
    print(f"ok: guide {data['guide']}, {len(data['stages'])} stage(s), {skills} skill(s)", file=out)
    return 0


def cmd_gems_save(args, out, err) -> int:
    try:
        data, path, status = save_gem_list(LOCAL_DIR, read_json_file(args.file))
    except (OSError, ValueError, DashboardError) as exc:
        print(f"error: {exc}", file=err)
        return 2
    print(f"saved {path.relative_to(LOCAL_DIR)}: {len(data['stages'])} stage(s) ({status})", file=out)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Optional local dashboard for the active Character.")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="start the page on 127.0.0.1")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--no-browser", action="store_true", help="do not try to open a browser")
    search = sub.add_parser("save-search", help="save a trade search the assistant built")
    search.add_argument("--name", required=True)
    search.add_argument("--summary", required=True, help="short filter summary")
    search.add_argument("--link", required=True, help=f"link that starts with {TRADE_PREFIX}")
    search.add_argument("--league")
    search.add_argument("--date", help="YYYY-MM-DD (default today)")
    watch = sub.add_parser("watch-add", help="add names to the price watchlist")
    watch.add_argument("names", nargs="+")
    watch.add_argument("--category", choices=prices.EXCHANGE_CATEGORIES + prices.STASH_CATEGORIES)
    watch.add_argument("--source", choices=WATCH_SOURCES, default="question")
    unwatch = sub.add_parser("watch-remove", help="remove a name from the price watchlist")
    unwatch.add_argument("name")
    check = sub.add_parser("gems-check", help="check a Stage Gem List file")
    check.add_argument("file")
    save = sub.add_parser("gems-save", help="check a Stage Gem List file and save it to local/")
    save.add_argument("file")
    return parser


def main(argv=None, out=sys.stdout, err=sys.stderr) -> int:
    args = build_parser().parse_args(argv)
    handlers = {
        "serve": cmd_serve, "save-search": cmd_save_search, "watch-add": cmd_watch_add,
        "watch-remove": cmd_watch_remove, "gems-check": cmd_gems_check, "gems-save": cmd_gems_save,
    }
    return handlers[args.command](args, out, err)


if __name__ == "__main__":
    sys.exit(main())
