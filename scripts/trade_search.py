#!/usr/bin/env python3
"""Run one Path of Exile 2 trade search for a rare item and print the cheapest listings.

Usage (same arguments as scripts/trade_link.py):
  python3 scripts/trade_search.py --league "<name>" --category <id> \
      [--stat "<modifier text>=<min>"]... [--max-price <n> --currency <exalted|chaos|divine>]
      [--max-level <n>]

Behaviour:
  - Off unless local/settings.json has "auto_search": true. Checked before any network call.
    Off: prints one line on stderr and exits 3.
  - Runs only when the user asks a question. One search, then one fetch of the cheapest
    listings. Requests are sequential.
  - Honours the X-Rate-Limit-* headers: waits out a window when the server says the
    limit is used up, and stops if that wait is longer than MAX_WAIT_SECONDS.
  - Stops at once on HTTP 403, 429, any other error, or a bot-check page. No retries.
  - Honest User-Agent. No login cookies. No browser imitation.

Success prints JSON on stdout: {"listings": [{"price": n, "currency": "..."}], "total": n, "url": "..."}
Failure prints JSON {"error": "...", "url": "..."} on stdout (the link is the fallback) and exits 1.
Python 3 standard library only.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from collections import namedtuple
from pathlib import Path
from typing import Callable
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))

import trade_link  # noqa: E402

SETTINGS_PATH = Path(__file__).resolve().parents[1] / "local" / "settings.json"
API_BASE = "https://www.pathofexile.com/api/trade2"
USER_AGENT = "poe2-assistant/1.0 (personal price check; one search at a time; no login)"
FETCH_LIMIT = 10
MAX_WAIT_SECONDS = 60
TIMEOUT_SECONDS = 20

Reply = namedtuple("Reply", "status headers text")


class Stop(Exception):
    """The search stopped and must not be retried."""


def auto_search_enabled(path: Path = SETTINGS_PATH) -> bool:
    """True only when the settings file exists and sets auto_search to true."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("auto_search") is True


def default_transport(url: str, body: dict | None = None) -> Reply:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    method = "GET"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return Reply(
                response.status,
                {k.lower(): v for k, v in response.headers.items()},
                response.read().decode("utf-8", "replace"),
            )
    except urllib.error.HTTPError as err:
        try:
            text = err.read().decode("utf-8", "replace")
        except OSError:
            text = ""
        return Reply(err.code, {k.lower(): v for k, v in err.headers.items()}, text)


def parse_limits(headers: dict[str, str]) -> list[list[int]]:
    """Return [max, window_seconds, used] for each limit the server reports."""
    rules = headers.get("x-rate-limit-rules")
    if not rules:
        return []
    limits: list[list[int]] = []
    for rule in rules.split(","):
        rule = rule.strip().lower()
        limit_str = headers.get(f"x-rate-limit-{rule}")
        state_str = headers.get(f"x-rate-limit-{rule}-state")
        if not limit_str or not state_str:
            continue
        for limit_part, state_part in zip(limit_str.split(","), state_str.split(",")):
            try:
                max_hits, window, _ = (int(x) for x in limit_part.split(":"))
                used, _, _ = (int(x) for x in state_part.split(":"))
            except ValueError:
                continue
            limits.append([max_hits, window, used])
    return limits


def wait_for_limits(limits: list[list[int]], sleep: Callable[[float], None]) -> None:
    for limit in limits:
        max_hits, window, used = limit
        if used >= max_hits:
            if window > MAX_WAIT_SECONDS:
                raise Stop(f"rate limit: server asks for a {window}s wait; not waiting")
            sleep(window)
            limit[2] = 0


def check_reply(reply: Reply) -> dict:
    if reply.status in (403, 429):
        raise Stop(f"stopped: HTTP {reply.status}; not retried")
    if reply.status != 200:
        raise Stop(f"stopped: HTTP {reply.status}")
    body = reply.text.lstrip()
    if body.startswith("<") or "html" in reply.headers.get("content-type", "").lower():
        raise Stop("stopped: bot check page returned; not retried")
    try:
        parsed = json.loads(reply.text)
    except ValueError:
        raise Stop("stopped: response is not JSON") from None
    if not isinstance(parsed, dict):
        raise Stop("stopped: unexpected response shape")
    if "error" in parsed:
        message = parsed["error"].get("message") if isinstance(parsed["error"], dict) else parsed["error"]
        raise Stop(f"stopped: trade site error: {message}")
    return parsed


def search_listings(
    league: str,
    query: dict,
    transport: Callable[..., Reply] = default_transport,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Run one search and one fetch. Returns the success payload. Raises Stop."""
    limits: list[list[int]] = []

    wait_for_limits(limits, sleep)
    search_url = f"{API_BASE}/search/poe2/{quote(league, safe='')}"
    reply = transport(search_url, {"query": query, "sort": {"price": "asc"}})
    limits = parse_limits(reply.headers)
    search = check_reply(reply)
    ids = [str(x) for x in (search.get("result") or [])]
    total = search.get("total", len(ids))
    query_id = search.get("id", "")

    listings: list[dict] = []
    if ids:
        wait_for_limits(limits, sleep)
        fetch_url = f"{API_BASE}/fetch/{','.join(ids[:FETCH_LIMIT])}?query={quote(str(query_id), safe='')}"
        reply = transport(fetch_url)
        limits = parse_limits(reply.headers)
        fetched = check_reply(reply)
        for entry in fetched.get("result") or []:
            if not isinstance(entry, dict):
                continue
            price = ((entry.get("listing") or {}).get("price")) or {}
            if "amount" not in price or "currency" not in price:
                continue
            listings.append({"price": price["amount"], "currency": price["currency"]})

    return {"listings": listings, "total": total}


def run(
    argv: list[str] | None,
    *,
    settings_path: Path = SETTINGS_PATH,
    transport: Callable[..., Reply] = default_transport,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, dict | None, str | None]:
    """Return (exit_code, payload, stderr_message). The payload is printed on stdout."""
    if not auto_search_enabled(settings_path):
        return 3, None, "auto_search is off; use the trade link instead"

    args = trade_link.build_parser().parse_args(argv)
    try:
        query, link, warnings = trade_link.plan(
            args.league, args.category, args.stat, args.max_price, args.currency,
            max_level=args.max_level,
        )
    except trade_link.LinkError as err:
        return 2, None, f"error: {err}"

    try:
        result = search_listings(args.league, query, transport=transport, sleep=sleep)
    except Stop as err:
        return 1, {"error": str(err), "url": link}, str(err)
    except (urllib.error.URLError, OSError, TimeoutError) as err:
        message = f"stopped: network error: {err}"
        return 1, {"error": message, "url": link}, message

    result["url"] = link
    return 0, result, None


def main(argv: list[str] | None = None) -> int:
    code, payload, message = run(argv)
    if payload is not None:
        print(json.dumps(payload, ensure_ascii=False))
    if message is not None:
        print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
