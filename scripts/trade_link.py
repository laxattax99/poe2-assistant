#!/usr/bin/env python3
"""Build a Path of Exile 2 trade search link for a rare item.

Usage:
  python3 scripts/trade_link.py --league "<name>" --category <id> \
      [--stat "<modifier text>=<min>"]... [--max-price <n> --currency <exalted|chaos|divine>]
      [--max-level <n>]

--max-level <n> keeps items whose level requirement is at most n (the Character's level).

Prints one URL on stdout. An unknown stat prints an error on stderr and exits 2.

The link is https://pathofexile2.com/trade/search/poe2/<league>/<b64>, where <b64>
is URL-safe base64 without padding of the gzip of the compact JSON query.

Stat ids come from scripts/data/trade_stats.json (see scripts/data/NOTICE-exiled-exchange-2.txt).
Python 3 standard library only. No network access.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

SITE_SEARCH = "https://pathofexile2.com/trade/search/poe2/"
DATA_PATH = Path(__file__).resolve().parent / "data" / "trade_stats.json"
CURRENCIES = ("exalted", "chaos", "divine")
MAX_LEVEL = 100


class LinkError(Exception):
    """A bad request: an unknown stat, a bad price, or missing input."""


def load_data(path: Path = DATA_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def stat_key(text: str) -> str:
    """Normalise a modifier text: drop sign, '#' placeholders, case, extra spaces."""
    s = text.strip().lstrip("+-").replace("#", "").lower()
    return re.sub(r"\s+", " ", s).strip()


def build_index(data: dict) -> dict[str, set[str]]:
    index: dict[str, set[str]] = {}
    for row in data["stats"]:
        index.setdefault(stat_key(row["text"]), set()).add(row["id"])
    return index


def resolve_stat(text: str, index: dict[str, set[str]]) -> str:
    key = stat_key(text)
    if not key:
        raise LinkError("empty stat text")
    ids = index.get(key)
    if not ids:
        raise LinkError(f"unknown stat: {text!r} (use the exact modifier text, e.g. '# to maximum Energy Shield')")
    if len(ids) > 1:
        raise LinkError(f"ambiguous stat: {text!r}")
    return next(iter(ids))


def parse_stat_spec(spec: str) -> tuple[str, float | int]:
    """Split '<modifier text>=<min>' at the last '='."""
    if "=" not in spec:
        raise LinkError(f"stat must be '<modifier text>=<min>': {spec!r}")
    text, raw_min = spec.rsplit("=", 1)
    try:
        value = float(raw_min)
    except ValueError:
        raise LinkError(f"stat minimum is not a number: {spec!r}") from None
    if value != value or value in (float("inf"), float("-inf")):
        raise LinkError(f"stat minimum is not finite: {spec!r}")
    minimum: float | int = int(value) if value.is_integer() else value
    return text, minimum


def build_query(
    category: str,
    stats: list[tuple[str, float | int]],
    max_price: float | int | None = None,
    currency: str | None = None,
    max_level: int | None = None,
) -> dict:
    """The trade query. Key order matches the links the player has opened."""
    filters: dict = {"type_filters": {"filters": {"category": {"option": category}}}}
    if max_level is not None:
        # Shape from Kvan7/Exiled-Exchange-2 (renderer/src/web/price-check/trade/pathofexile-trade.ts):
        # req_filters.filters.lvl.max is the highest level requirement an item can have.
        filters["req_filters"] = {"filters": {"lvl": {"max": max_level}}}
    if max_price is not None:
        filters["trade_filters"] = {
            "filters": {"price": {"option": currency, "max": max_price}}
        }
    return {
        "status": {"option": "securable"},
        "stats": [
            {
                "type": "and",
                "filters": [{"id": stat_id, "value": {"min": minimum}} for stat_id, minimum in stats],
            }
        ],
        "filters": filters,
    }


def encode_query(query: dict) -> str:
    raw = json.dumps(query, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    packed = gzip.compress(raw, mtime=0)
    return base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def build_link(league: str, query: dict) -> str:
    return f"{SITE_SEARCH}{quote(league, safe='')}/{encode_query(query)}"


def plan(
    league: str,
    category: str,
    stat_specs: list[str],
    max_price: float | int | None = None,
    currency: str | None = None,
    data: dict | None = None,
    max_level: int | None = None,
) -> tuple[dict, str, list[str]]:
    """Return (query, link, warnings). Raises LinkError on bad input."""
    if not league.strip():
        raise LinkError("league is empty")
    if not category.strip():
        raise LinkError("category is empty")
    if (max_price is None) != (currency is None):
        raise LinkError("--max-price and --currency must be given together")
    if currency is not None and currency not in CURRENCIES:
        raise LinkError(f"currency must be one of {', '.join(CURRENCIES)}")
    if max_price is not None and max_price <= 0:
        raise LinkError("--max-price must be above 0")
    if isinstance(max_price, float) and max_price.is_integer():
        max_price = int(max_price)
    if max_level is not None and (isinstance(max_level, bool) or not isinstance(max_level, int)
                                  or not 1 <= max_level <= MAX_LEVEL):
        raise LinkError(f"--max-level must be a whole number from 1 to {MAX_LEVEL}")

    data = data if data is not None else load_data()
    index = build_index(data)
    stats = []
    for spec in stat_specs:
        text, minimum = parse_stat_spec(spec)
        stats.append((resolve_stat(text, index), minimum))

    warnings = []
    if category not in data.get("categories", []):
        warnings.append(f"note: category {category!r} is not in the known list; check the trade site accepts it")

    query = build_query(category, stats, max_price, currency, max_level)
    return query, build_link(league, query), warnings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build a PoE2 trade search link.")
    parser.add_argument("--league", required=True)
    parser.add_argument("--category", required=True, help="trade category id, e.g. accessory.amulet")
    parser.add_argument("--stat", action="append", default=[], metavar="TEXT=MIN",
                        help="modifier text and minimum; repeatable")
    parser.add_argument("--max-price", type=float, default=None)
    parser.add_argument("--currency", choices=CURRENCIES, default=None)
    parser.add_argument("--max-level", type=int, default=None, metavar="N",
                        help="highest item level requirement to keep (the Character's level)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        _, link, warnings = plan(
            args.league, args.category, args.stat, args.max_price, args.currency,
            max_level=args.max_level,
        )
    except LinkError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    for line in warnings:
        print(line, file=sys.stderr)
    print(link)
    return 0


if __name__ == "__main__":
    sys.exit(main())
