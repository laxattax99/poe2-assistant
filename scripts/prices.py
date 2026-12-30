#!/usr/bin/env python3
"""Current PoE2 prices from poe.ninja (read-only, cached).

Commands:
  leagues                          list economy leagues
  categories                       list the price categories this tool reads
  rates [--league L]               divine, exalted and chaos rates
  price NAME... [--league L] [--category C] [--json] [--refresh]
  list CATEGORY [--league L] [--limit N] [--json] [--refresh]
  status                           show cache files and their ages

League: --league, else the league line of the active Character. A missing
league stops with exit 2. Prices are fetched only when a command needs them,
and each category is reused for one hour (CACHE_TTL). Data older than one day
is flagged. A missing price is never estimated.

Cache: local/cache/prices/ (not committed, not wiki content).
Python 3 standard library only. One request at a time. The API is undocumented:
an unexpected shape stops with an error, or falls back to cache with a warning.

Exit codes: 0 ok, 1 not found or no data, 2 league or usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://poe.ninja/poe2/api"
INDEX_URL = f"{BASE_URL}/data/index-state"
EXCHANGE_URL = BASE_URL + "/economy/exchange/current/overview?league={league}&type={type}"
STASH_URL = BASE_URL + "/economy/stash/current/item/overview?league={league}&type={type}"
USER_AGENT = (
    "poe2-assistant-prices/1.0 (personal price lookup for a local assistant; "
    "sequential requests; contact: repository owner)"
)
TIMEOUT_SECONDS = 30
DELAY_SECONDS = 1.0
CACHE_TTL = 3600
STALE_WARN_SECONDS = 86400
THIN_LISTINGS = 10
THIN_VOLUME_RATIO = 0.01
SCHEMA = 1

# Verified against poe.ninja. Zero-line answers (for example Omens) are
# treated as "no data" and are not listed here.
EXCHANGE_CATEGORIES = (
    "Currency", "Fragments", "Essences", "UncutGems", "Runes", "Abyss",
    "Ritual", "Expedition", "Idols", "Breach", "Delirium", "SoulCores",
)
STASH_CATEGORIES = ("UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueJewels")
# Search order for a name with no --category: common currency first, then uniques.
SEARCH_ORDER = (
    "Currency", "Essences", "Fragments", "UncutGems", "Runes",
    *STASH_CATEGORIES, "Abyss", "Ritual", "Expedition", "Idols", "Breach", "Delirium", "SoulCores",
)

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_DIR = REPO_ROOT / "local"
CACHE_DIR = LOCAL_DIR / "cache" / "prices"


class PricesError(Exception):
    """A user-facing failure. Printed without a traceback."""


class ShapeError(PricesError):
    """The API answer does not match the shape this tool expects."""


class LeagueError(PricesError):
    """No league is set, or the league is unknown."""


# ---------------------------------------------------------------- time helpers

def utc_iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def describe_age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "under 1 min"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 86400:
        return f"{seconds // 3600} h"
    days = seconds // 86400
    return "1 day" if days == 1 else f"{days} days"


# ---------------------------------------------------------------- fetching

def http_get_json(url: str):
    """One GET with an honest User-Agent. No retries: a failure falls back to cache or stops."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        raise PricesError(f"poe.ninja returned HTTP {exc.code}")
    except (urllib.error.URLError, OSError) as exc:
        raise PricesError(f"cannot reach poe.ninja: {exc}")
    try:
        return json.loads(body)
    except ValueError:
        raise ShapeError("poe.ninja answer is not JSON")


def _num(value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ShapeError(f"shape changed: {where} is not a number")
    return float(value)


def _rates(doc: dict, category: str) -> dict:
    core = doc.get("core")
    if not isinstance(core, dict):
        raise ShapeError(f"shape changed: {category} has no core block")
    rates = core.get("rates")
    lines = doc.get("lines")
    if isinstance(lines, list) and not lines and not rates:
        raise PricesError(f"no data for category {category!r}; check the category name")
    if core.get("primary") != "divine":
        raise ShapeError(f"shape changed: primary currency is {core.get('primary')!r}, expected 'divine'")
    if not isinstance(rates, dict):
        raise ShapeError(f"shape changed: {category} has no rates")
    return {
        "divine": 1.0,
        "exalted": _num(rates.get("exalted"), "rates.exalted"),
        "chaos": _num(rates.get("chaos"), "rates.chaos"),
    }


def _spark_change(line: dict):
    spark = line.get("sparkline") or line.get("sparkLine")
    if spark is None:
        return None
    if not isinstance(spark, dict):
        raise ShapeError("shape changed: sparkline is not an object")
    total = spark.get("totalChange")
    return None if total is None else _num(total, "sparkline.totalChange")


def normalize(category: str, doc) -> dict:
    """Turn one API answer into {'core': rates per divine, 'rows': [...]}.

    Each row: name, base, kind, value_divine, listings, volume, volume_ratio, change_7d.
    value_divine is the price of one unit in divine. Raises PricesError or ShapeError.
    """
    if not isinstance(doc, dict):
        raise ShapeError("shape changed: answer is not an object")
    rates = _rates(doc, category)
    lines = doc.get("lines")
    if not isinstance(lines, list):
        raise ShapeError(f"shape changed: {category} has no lines list")
    rows = []
    if category in STASH_CATEGORIES:
        for line in lines:
            if not isinstance(line, dict) or not isinstance(line.get("name"), str):
                raise ShapeError("shape changed: stash line has no name")
            base = line.get("baseType")
            rows.append({
                "name": line["name"],
                "base": base if isinstance(base, str) else None,
                "kind": "stash",
                "value_divine": _num(line.get("primaryValue"), "primaryValue"),
                "listings": _num(line.get("listingCount"), "listingCount"),
                "volume": None,
                "change_7d": _spark_change(line),
            })
    else:
        items = doc.get("items")
        if not isinstance(items, list):
            raise ShapeError(f"shape changed: {category} has no items list")
        names = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("name"), str):
                raise ShapeError("shape changed: item without id or name")
            names[item["id"]] = item["name"]
        for line in lines:
            if not isinstance(line, dict) or not isinstance(line.get("id"), str):
                raise ShapeError("shape changed: exchange line has no id")
            name = names.get(line["id"])
            if name is None:
                raise ShapeError(f"shape changed: no name for id {line['id']!r}")
            rows.append({
                "name": name,
                "base": None,
                "kind": "exchange",
                "value_divine": _num(line.get("primaryValue"), "primaryValue"),
                "listings": None,
                "volume": _num(line.get("volumePrimaryValue"), "volumePrimaryValue"),
                "change_7d": _spark_change(line),
            })
    add_volume_ratio(rows)
    return {"core": rates, "rows": rows}


def add_volume_ratio(rows: list) -> None:
    """Set volume_ratio: reported volume divided by the category median.

    The unit of volumePrimaryValue is not documented, so the thin rule uses a
    ratio. A ratio does not depend on the unit.
    """
    volumes = [r["volume"] for r in rows if r["volume"] is not None]
    median = sorted(volumes)[len(volumes) // 2] if volumes else 0.0
    for row in rows:
        row["volume_ratio"] = (row["volume"] / median) if (row["volume"] is not None and median > 0) else None


def normalize_leagues(doc) -> list:
    if not isinstance(doc, dict) or not isinstance(doc.get("economyLeagues"), list):
        raise ShapeError("shape changed: index-state has no economyLeagues list")
    out = []
    for league in doc["economyLeagues"]:
        if not isinstance(league, dict) or not isinstance(league.get("name"), str):
            raise ShapeError("shape changed: league without a name")
        out.append({"name": league["name"], "indexed": bool(league.get("indexed"))})
    return out


def thin_reason(row: dict):
    """Thin-data rule. Returns the reason, or None when the data is not thin."""
    if row["listings"] is not None:
        if row["listings"] < THIN_LISTINGS:
            return f"fewer than {THIN_LISTINGS} listings"
        return None
    if row["volume_ratio"] is not None and row["volume_ratio"] < THIN_VOLUME_RATIO:
        return f"reported volume under {THIN_VOLUME_RATIO:.0%} of the category median"
    return None


# ---------------------------------------------------------------- cache and client

def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "league"


class Client:
    """Fetches poe.ninja data with a one-hour cache and one request at a time."""

    def __init__(self, cache_dir: Path = CACHE_DIR, fetch=http_get_json, now=time.time,
                 sleep=time.sleep, delay=DELAY_SECONDS):
        self.cache_dir = Path(cache_dir)
        self._fetch = fetch
        self._now = now
        self._sleep = sleep
        self._delay = delay
        self._last = None

    def _get(self, url: str):
        if self._last is not None:
            wait = self._delay - (self._now() - self._last)
            if wait > 0:
                self._sleep(wait)
        try:
            return self._fetch(url)
        finally:
            self._last = self._now()

    def _read(self, path: Path):
        if not path.exists():
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return record if isinstance(record, dict) and record.get("schema") == SCHEMA else None

    def _write(self, path: Path, record: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(record, handle, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def _cached_or_fail(self, cached, exc: PricesError) -> dict:
        if cached is None:
            raise exc
        cached["source"] = "stale"
        cached["fetch_error"] = str(exc)
        return cached

    def leagues(self, refresh: bool = False) -> list:
        path = self.cache_dir / "index-state.json"
        cached = self._read(path)
        now = self._now()
        if cached and not refresh and now - cached["fetched_at"] < CACHE_TTL:
            return cached["leagues"]
        try:
            leagues = normalize_leagues(self._get(INDEX_URL))
        except PricesError as exc:
            return self._cached_or_fail(cached, exc)["leagues"]
        self._write(path, {"schema": SCHEMA, "fetched_at": now, "leagues": leagues})
        return leagues

    def category(self, league: str, category: str, refresh: bool = False) -> dict:
        if category not in EXCHANGE_CATEGORIES and category not in STASH_CATEGORIES:
            raise PricesError(f"unknown category {category!r}; run: prices.py categories")
        kind = "stash" if category in STASH_CATEGORIES else "exchange"
        path = self.cache_dir / _slug(league) / f"{category}.json"
        cached = self._read(path)
        now = self._now()
        if cached and not refresh and now - cached["fetched_at"] < CACHE_TTL:
            cached["source"] = "cache"
            return cached
        template = STASH_URL if kind == "stash" else EXCHANGE_URL
        url = template.format(league=urllib.parse.quote(league), type=category)
        try:
            normal = normalize(category, self._get(url))
        except PricesError as exc:
            return self._cached_or_fail(cached, exc)
        record = {
            "schema": SCHEMA, "league": league, "category": category, "kind": kind,
            "fetched_at": now, "core": normal["core"], "rows": normal["rows"],
        }
        self._write(path, record)
        record["source"] = "fresh"
        return record

    def cache_files(self) -> list:
        if not self.cache_dir.exists():
            return []
        return sorted(p for p in self.cache_dir.rglob("*.json") if p.is_file())


# ---------------------------------------------------------------- league and Character

def character_league(local_dir: Path):
    """The league of the active Character, or None when it is missing."""
    active = local_dir / "characters" / "ACTIVE.md"
    if not active.exists():
        return None
    match = re.search(r"^active:\s*(\S+)", active.read_text(encoding="utf-8"), re.M)
    if not match or match.group(1) == "none":
        return None
    character = local_dir / "characters" / f"{match.group(1)}.md"
    if not character.exists():
        return None
    line = re.search(r"^league:[ \t]*(.*?)[ \t]*(?:#.*)?$", character.read_text(encoding="utf-8"), re.M)
    if not line:
        return None
    value = line.group(1).strip()
    return None if value in ("", "unknown") else value


def resolve_league(arg, local_dir: Path, client: Client) -> str:
    league = arg.strip() if arg else character_league(local_dir)
    if not league:
        raise LeagueError(
            "league is not set. Ask the player once: which league do they play? "
            "Then save it as league in the Character file."
        )
    names = {l["name"].casefold(): l["name"] for l in client.leagues()}
    if league.casefold() not in names:
        known = ", ".join(sorted(names.values()))
        raise LeagueError(f"unknown league {league!r}. poe.ninja lists: {known}")
    return names[league.casefold()]


# ---------------------------------------------------------------- rendering

def row_values(row: dict, rates: dict) -> dict:
    value = row["value_divine"]
    return {"divine": value, "exalted": value * rates["exalted"], "chaos": value * rates["chaos"]}


def row_record(row: dict, record: dict, now: float) -> dict:
    age = max(0, now - record["fetched_at"])
    return {
        "name": row["name"], "base": row["base"], "category": record["category"],
        "league": record["league"], "values": row_values(row, record["core"]),
        "listings": row["listings"], "volume": row["volume"],
        "change_7d_percent": row["change_7d"], "thin": thin_reason(row),
        "fetched_at": utc_iso(record["fetched_at"]), "age_seconds": int(age),
        "source": record.get("source", "cache"), "fetch_error": record.get("fetch_error"),
        "stale_warning": age > STALE_WARN_SECONDS,
    }


def header_lines(record: dict, now: float) -> list:
    age = now - record["fetched_at"]
    lines = []
    if record.get("source") == "stale":
        lines.append(f"Fetch failed: {record.get('fetch_error')}. Showing cached data.")
    if age > STALE_WARN_SECONDS:
        lines.append(f"WARNING: data is {describe_age(age)} old. Recheck before you sell or buy.")
    return lines


def format_row(item: dict) -> list:
    base = f" ({item['base']})" if item["base"] else ""
    v = item["values"]
    out = [f"{item['name']}{base} [{item['category']}]"]
    out.append(f"  Value: {v['divine']:,.4f} divine | {v['exalted']:,.2f} exalted | {v['chaos']:,.2f} chaos")
    if item["listings"] is not None:
        out.append(f"  Listings: {int(item['listings']):,}")
    else:
        out.append(f"  Reported volume: {item['volume']:,.2f} (unit not confirmed)")
    change = item["change_7d_percent"]
    out.append("  7-day change: " + (f"{change:+.2f}%" if change is not None else "not in data") + " (report only)")
    out.append(f"  Age: {describe_age(item['age_seconds'])} (fetched {item['fetched_at']})")
    if item["thin"]:
        out.append(f"  Low confidence: {item['thin']}")
    return out


# ---------------------------------------------------------------- commands

def match_rows(rows: list, query: str) -> list:
    q = query.casefold().strip()

    def keys(row):
        full = f"{row['name']} {row['base']}" if row["base"] else row["name"]
        return row["name"].casefold(), full.casefold()

    exact = [r for r in rows if q in keys(r)]
    if exact:
        return exact
    return [r for r in rows if any(q in k for k in keys(r))]


def find_price(client: Client, league: str, query: str, category, refresh: bool, now: float):
    """First category (in search order) with a match. Returns (record, matches) or (None, [])."""
    order = (category,) if category else SEARCH_ORDER
    for cat in order:
        record = client.category(league, cat, refresh=refresh)
        matches = match_rows(record["rows"], query)
        if matches:
            return record, matches
    return None, []


def cmd_leagues(client, args, out, err):
    for league in client.leagues(refresh=args.refresh):
        flag = " (indexed)" if league["indexed"] else ""
        print(f"{league['name']}{flag}", file=out)
    return 0


def cmd_categories(args, out):
    print("Exchange: " + ", ".join(EXCHANGE_CATEGORIES), file=out)
    print("Stash (uniques): " + ", ".join(STASH_CATEGORIES), file=out)
    return 0


def cmd_rates(client, league, args, out):
    record = client.category(league, "Currency", refresh=args.refresh)
    now = client._now()
    core = record["core"]
    for line in header_lines(record, now):
        print(line, file=out)
    print(f"Rates (league {league}): 1 divine = {core['exalted']:,.2f} exalted = {core['chaos']:,.2f} chaos.", file=out)
    print(f"Age: {describe_age(now - record['fetched_at'])} (fetched {utc_iso(record['fetched_at'])}). Source: poe.ninja Currency overview.", file=out)
    return 0


def cmd_price(client, league, args, out, err):
    now = client._now()
    results = []
    missing = []
    seen = {}
    for query in args.names:
        record, matches = find_price_cached(client, league, query, args.category, args.refresh, seen, now)
        if not matches:
            missing.append(query)
            continue
        results.append((query, [row_record(m, record, now) for m in matches[:5]], record))
    if args.json:
        payload = [{"query": q, "matches": ms} for q, ms, _ in results]
        payload += [{"query": q, "matches": []} for q in missing]
        print(json.dumps(payload, ensure_ascii=False, indent=1), file=out)
    else:
        for query, items, record in results:
            for line in header_lines(record, now):
                print(line, file=out)
            for item in items:
                for line in format_row(item):
                    print(line, file=out)
            print(file=out)
        for query in missing:
            print(f"Not found: {query!r} in the categories searched. No price given. Do not estimate.", file=out)
    return 0 if not missing else 1


def find_price_cached(client, league, query, category, refresh, seen, now):
    """find_price, but each category is loaded once per run."""
    order = (category,) if category else SEARCH_ORDER
    for cat in order:
        if cat not in seen:
            seen[cat] = client.category(league, cat, refresh=refresh)
        record = seen[cat]
        matches = match_rows(record["rows"], query)
        if matches:
            return record, matches
    return None, []


def cmd_list(client, league, args, out):
    record = client.category(league, args.category, refresh=args.refresh)
    now = client._now()
    rows = sorted(record["rows"], key=lambda r: -r["value_divine"])[: args.limit]
    items = [row_record(r, record, now) for r in rows]
    if args.json:
        print(json.dumps({"league": league, "category": args.category, "items": items}, ensure_ascii=False, indent=1), file=out)
        return 0
    for line in header_lines(record, now):
        print(line, file=out)
    for item in items:
        for line in format_row(item):
            print(line, file=out)
        print(file=out)
    return 0


def cmd_status(client, out):
    now = client._now()
    files = client.cache_files()
    if not files:
        print("No cached prices.", file=out)
        return 0
    for path in files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            fetched = record["fetched_at"]
        except (OSError, ValueError, KeyError):
            continue
        rel = path.relative_to(client.cache_dir)
        print(f"{rel}: age {describe_age(now - fetched)}", file=out)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="Current PoE2 prices from poe.ninja (read-only, cached).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("leagues", help="list economy leagues").add_argument("--refresh", action="store_true")
    sub.add_parser("categories", help="list price categories")
    rates = sub.add_parser("rates", help="divine, exalted and chaos rates")
    rates.add_argument("--league")
    rates.add_argument("--refresh", action="store_true")
    price = sub.add_parser("price", help="price one or more items by name")
    price.add_argument("names", nargs="+")
    price.add_argument("--league")
    price.add_argument("--category", choices=EXCHANGE_CATEGORIES + STASH_CATEGORIES)
    price.add_argument("--json", action="store_true")
    price.add_argument("--refresh", action="store_true")
    lst = sub.add_parser("list", help="top items in one category by value")
    lst.add_argument("category", choices=EXCHANGE_CATEGORIES + STASH_CATEGORIES)
    lst.add_argument("--league")
    lst.add_argument("--limit", type=int, default=20)
    lst.add_argument("--json", action="store_true")
    lst.add_argument("--refresh", action="store_true")
    sub.add_parser("status", help="show cache ages")
    return parser


def run(argv=None, *, client=None, local_dir=LOCAL_DIR, out=sys.stdout, err=sys.stderr) -> int:
    args = build_parser().parse_args(argv)
    client = client or Client()
    try:
        if args.command == "categories":
            return cmd_categories(args, out)
        if args.command == "status":
            return cmd_status(client, out)
        if args.command == "leagues":
            return cmd_leagues(client, args, out, err)
        league = resolve_league(getattr(args, "league", None), local_dir, client)
        if args.command == "rates":
            return cmd_rates(client, league, args, out)
        if args.command == "price":
            return cmd_price(client, league, args, out, err)
        if args.command == "list":
            return cmd_list(client, league, args, out)
    except LeagueError as exc:
        print(f"error: {exc}", file=err)
        return 2
    except PricesError as exc:
        print(f"error: {exc}", file=err)
        return 1
    return 2


def main(argv=None) -> int:
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
