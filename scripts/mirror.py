#!/usr/bin/env python3
"""Read-only local mirror of the Path of Exile 2 Wiki (poe2wiki.net).

Commands:
  refresh [--if-older-than 7d] [--force] [--limit N]
  status
  search <terms...> [--limit N]
  page <title...>

Python 3 standard library only. Writes only under raw/official-wiki/.
Requests are sequential, paced, and identify this tool honestly in the
User-Agent. Browser User-Agents are never imitated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

API_URL = "https://www.poe2wiki.net/api.php"
WIKI_URL = "https://www.poe2wiki.net/wiki/"
USER_AGENT = (
    "poe2-assistant-mirror/1.0 (personal, read-only copy of the Path of Exile 2 Wiki "
    "for a local assistant; sequential requests; contact: repository owner)"
)
LICENSE = "CC BY-NC-SA 3.0"
SOURCE_NAME = "Path of Exile 2 Wiki (poe2wiki.net)"
DELAY_SECONDS = 1.0
BATCH_SIZE = 50
LIST_SIZE = 500
MAX_RETRIES = 6
MAX_BACKOFF = 300.0
STALE_SECONDS = 7 * 86400
STATE_VERSION = 1

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MIRROR_DIR = REPO_ROOT / "raw" / "official-wiki"
STATE_NAME = ".mirror-state.json"

HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
BLOCK_TAGS = {
    "p", "div", "ul", "ol", "dl", "dt", "dd", "table", "tr", "caption",
    "blockquote", "section", "article", "hr", "pre", "figure",
}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "source", "track", "wbr",
}
SKIP_TAGS = {"script", "style", "noscript", "button", "form", "select", "textarea", "svg"}
SKIP_CLASSES = {
    "mw-editsection", "reference", "mw-empty-elt", "printfooter", "catlinks",
    "noprint", "mw-jump-link", "mw-headline-anchor",
}


class MirrorError(Exception):
    """A user-facing failure. The message is printed without a traceback."""


class ApiError(MirrorError):
    pass


# ---------------------------------------------------------------- time helpers

def utc_iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_age(text: str) -> int:
    """Parse '7d', '36h', '90m', '2w', '30s' into seconds."""
    match = re.fullmatch(r"(\d+)([smhdw])", text.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"invalid age {text!r}; use e.g. 7d, 36h, 2w")
    factor = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[match.group(2)]
    return int(match.group(1)) * factor


def describe_age(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


# ---------------------------------------------------------------- file helpers

def atomic_write(path: Path, text: str) -> None:
    """Write text so readers never see a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def base_name(title: str) -> str:
    """A filesystem-safe stem for a title. Unsafe characters become '_'."""
    text = unicodedata.normalize("NFC", title).strip()
    chars = []
    for ch in text:
        if ch.isalnum() or ch in "-()'&+!,.":
            chars.append(ch)
        else:
            chars.append("_")
    stem = re.sub(r"_+", "_", "".join(chars)).strip("._")
    if not stem:
        stem = "untitled"
    if len(stem) > 120:
        stem = stem[:120].rstrip("._")
    return stem


def assign_filenames(new_titles, taken):
    """Choose unique file names, comparing case-insensitively (macOS).

    `taken` holds casefolded names already in use and is updated in place.
    A clash gets a short hash of the title, so names never move later.
    """
    names = {}
    for title in sorted(new_titles):
        stem = base_name(title)
        candidate = f"{stem}.md"
        if candidate.casefold() in taken:
            digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:8]
            candidate = f"{stem[:110]}-{digest}.md"
            counter = 2
            while candidate.casefold() in taken:
                candidate = f"{stem[:110]}-{digest}-{counter}.md"
                counter += 1
        taken.add(candidate.casefold())
        names[title] = candidate
    return names


def page_url(title: str) -> str:
    return WIKI_URL + urllib.parse.quote(title.replace(" ", "_"), safe="()'!*,~:/&+-.")


def front_matter(fields) -> str:
    lines = ["---"]
    for key, value in fields:
        if value is None:
            lines.append(f"{key}: null")
        elif isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, int):
            lines.append(f"{key}: {value}")
        else:
            lines.append(f"{key}: {json.dumps(str(value), ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def page_document(title, info_fields, body) -> str:
    fields = [("title", title), ("url", page_url(title))] + info_fields + [
        ("license", LICENSE),
        ("source", SOURCE_NAME),
    ]
    text = body if body.endswith("\n") else body + "\n"
    return front_matter(fields) + "\n" + text


def parse_redirect(content: str):
    stripped = content.lstrip()
    if not stripped.upper().startswith("#REDIRECT"):
        return None
    match = re.search(r"\[\[([^\]|#]+)", stripped)
    return match.group(1).strip() if match else None


# ---------------------------------------------------------------- state

def state_path(mirror_dir: Path) -> Path:
    return mirror_dir / STATE_NAME


def load_state(mirror_dir: Path) -> dict:
    path = state_path(mirror_dir)
    if not path.exists():
        return {
            "version": STATE_VERSION,
            "pages": {},
            "last_refresh_completed": None,
            "refresh_in_progress": False,
        }
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def save_state(mirror_dir: Path, state: dict) -> None:
    atomic_write(state_path(mirror_dir), json.dumps(state, indent=1, sort_keys=True, ensure_ascii=False))


# ---------------------------------------------------------------- API client

class Api:
    """Sequential MediaWiki API client with pacing, maxlag and backoff."""

    def __init__(self, delay=DELAY_SECONDS, sleep=time.sleep, clock=time.monotonic, log=None):
        self.delay = delay
        self._sleep = sleep
        self._clock = clock
        self._last = None
        self._log = log or (lambda message: None)

    def _pace(self):
        if self._last is not None:
            wait = self.delay - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def get(self, **params):
        params.update({"format": "json", "formatversion": "2", "maxlag": "5"})
        url = API_URL + "?" + urllib.parse.urlencode(params)
        for attempt in range(MAX_RETRIES + 1):
            self._pace()
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
            )
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    data = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES:
                    wait = retry_after(exc) or backoff(attempt)
                    self._log(f"HTTP {exc.code}; backing off {wait:.0f}s")
                    self._sleep(wait)
                    continue
                raise ApiError(f"HTTP {exc.code} from the wiki API") from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                if attempt < MAX_RETRIES:
                    wait = backoff(attempt)
                    self._log(f"network error ({exc}); retrying in {wait:.0f}s")
                    self._sleep(wait)
                    continue
                raise ApiError(f"network error talking to the wiki API: {exc}") from exc
            error = data.get("error")
            if error:
                if error.get("code") == "maxlag" and attempt < MAX_RETRIES:
                    wait = backoff(attempt)
                    self._log(f"server lagging (maxlag); waiting {wait:.0f}s")
                    self._sleep(wait)
                    continue
                raise ApiError(f"wiki API error {error.get('code')}: {error.get('info')}")
            return data
        raise ApiError("wiki API retries exhausted")


def backoff(attempt: int) -> float:
    return min(MAX_BACKOFF, 5.0 * (2 ** attempt))


def retry_after(exc) -> float:
    value = exc.headers.get("Retry-After") if exc.headers else None
    try:
        return min(MAX_BACKOFF, float(value))
    except (TypeError, ValueError):
        return 0.0


def _normalized_back(query) -> dict:
    return {item["to"]: item["from"] for item in query.get("normalized", [])}


def list_titles(api: Api, limit=None) -> list:
    """All main-namespace titles, articles and redirects, sorted by MediaWiki."""
    titles = []
    cont = None
    while True:
        size = LIST_SIZE if limit is None else max(1, min(LIST_SIZE, limit - len(titles)))
        params = {"action": "query", "list": "allpages", "apnamespace": 0, "aplimit": size}
        if cont:
            params["apcontinue"] = cont
        data = api.get(**params)
        titles.extend(item["title"] for item in data["query"]["allpages"])
        cont = data.get("continue", {}).get("apcontinue")
        if not cont or (limit is not None and len(titles) >= limit):
            break
    return titles[:limit] if limit is not None else titles


def fetch_revision_info(api: Api, titles) -> dict:
    """Current revision id and timestamp for each title. No page content."""
    found = {}
    for start in range(0, len(titles), BATCH_SIZE):
        batch = titles[start:start + BATCH_SIZE]
        data = api.get(
            action="query", prop="revisions", titles="|".join(batch), rvprop="ids|timestamp"
        )
        query = data["query"]
        back = _normalized_back(query)
        for page in query["pages"]:
            if page.get("missing") or not page.get("revisions"):
                continue
            rev = page["revisions"][0]
            found[back.get(page["title"], page["title"])] = {
                "revid": rev["revid"],
                "timestamp": rev["timestamp"],
            }
    return found


def fetch_contents(api: Api, titles) -> dict:
    """Wikitext for each title, keyed by the requested title."""
    found = {}
    for start in range(0, len(titles), BATCH_SIZE):
        batch = titles[start:start + BATCH_SIZE]
        data = api.get(
            action="query",
            prop="revisions",
            titles="|".join(batch),
            rvprop="ids|timestamp|content",
            rvslots="main",
        )
        query = data["query"]
        back = _normalized_back(query)
        for page in query["pages"]:
            requested = back.get(page["title"], page["title"])
            if page.get("missing") or not page.get("revisions"):
                found[requested] = {"missing": True}
                continue
            rev = page["revisions"][0]
            content = rev["slots"]["main"]["content"]
            found[requested] = {
                "missing": False,
                "revid": rev["revid"],
                "timestamp": rev["timestamp"],
                "content": content,
            }
    return found


# ---------------------------------------------------------------- refresh

def refresh(api: Api, mirror_dir: Path, *, limit=None, if_older_than=None, force=False,
            now=None, log=print) -> dict:
    now = time.time() if now is None else now
    pages_dir = mirror_dir / "pages"
    state = load_state(mirror_dir)
    known = state["pages"]
    last = state.get("last_refresh_completed")

    if if_older_than is not None and not force and last is not None and now - last < if_older_than:
        log(f"mirror is fresh (last complete refresh {describe_age(now - last)} ago); nothing to do")
        return {"skipped": True}

    state["refresh_in_progress"] = True
    save_state(mirror_dir, state)

    listing = list_titles(api, limit)
    listed = set(listing)
    log(f"listing: {len(listing)} titles")

    deleted = [] if limit is not None else [title for title in known if title not in listed]
    for title in deleted:
        entry = known.pop(title)
        try:
            (pages_dir / entry["file"]).unlink()
        except FileNotFoundError:
            pass
    if deleted:
        save_state(mirror_dir, state)
        log(f"removed {len(deleted)} pages that no longer exist")

    existing = [title for title in listing if title in known]
    revisions = fetch_revision_info(api, existing)
    changed = [
        title for title in listing
        if title not in known
        or revisions.get(title, {}).get("revid") != known[title]["revid"]
        or not (pages_dir / known[title]["file"]).exists()
    ]
    log(f"changed or new: {len(changed)} of {len(listing)}")

    taken = {known[title]["file"].casefold() for title in listed if title in known}
    names = assign_filenames([title for title in changed if title not in known], taken)

    written = missing = 0
    for start in range(0, len(changed), BATCH_SIZE):
        batch = changed[start:start + BATCH_SIZE]
        contents = fetch_contents(api, batch)
        for title in batch:
            info = contents.get(title, {"missing": True})
            if info["missing"]:
                if title in known:
                    try:
                        (pages_dir / known[title]["file"]).unlink()
                    except FileNotFoundError:
                        pass
                    known.pop(title)
                missing += 1
                continue
            name = known[title]["file"] if title in known else names[title]
            body = info["content"]
            atomic_write(pages_dir / name, page_document(title, [
                ("revision_id", info["revid"]),
                ("revision_timestamp", info["timestamp"]),
                ("retrieved", utc_iso(now)),
                ("redirect_to", parse_redirect(body)),
            ], body))
            known[title] = {
                "file": name,
                "revid": info["revid"],
                "timestamp": info["timestamp"],
                "redirect_to": parse_redirect(body),
            }
            written += 1
        save_state(mirror_dir, state)
        log(f"progress: {min(start + BATCH_SIZE, len(changed))}/{len(changed)} changed pages handled")

    state["refresh_in_progress"] = False
    if limit is None:
        state["last_refresh_completed"] = int(now)
    save_state(mirror_dir, state)
    summary = {
        "listed": len(listing),
        "written": written,
        "unchanged": len(listing) - len(changed),
        "deleted": len(deleted),
        "missing": missing,
        "partial": limit is not None,
    }
    log(f"done: {written} written, {summary['unchanged']} unchanged, {len(deleted)} deleted"
        + (" (partial run: --limit, deletions skipped, refresh not marked complete)" if limit else ""))
    return summary


# ---------------------------------------------------------------- page

class _RenderedTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._out = []
        self._stack = []
        self._skip = 0

    def _emit(self, text):
        if self._skip == 0:
            self._out.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in VOID_TAGS:
            if tag == "br":
                self._emit("\n")
            return
        attr = dict(attrs)
        classes = set((attr.get("class") or "").split())
        skipping = tag in SKIP_TAGS or bool(classes & SKIP_CLASSES) or attr.get("id") == "toc"
        self._stack.append((tag, skipping))
        if skipping:
            self._skip += 1
            return
        if tag in HEADINGS:
            self._emit("\n\n" + "#" * (HEADINGS[tag] + 1) + " ")
        elif tag == "li":
            self._emit("\n- ")
        elif tag in ("td", "th"):
            self._emit(" | ")
        elif tag in BLOCK_TAGS:
            self._emit("\n")

    def handle_endtag(self, tag):
        index = None
        for position in range(len(self._stack) - 1, -1, -1):
            if self._stack[position][0] == tag:
                index = position
                break
        if index is None:
            return
        while len(self._stack) > index:
            _, skipping = self._stack.pop()
            if skipping:
                self._skip -= 1
        if tag in HEADINGS or tag in BLOCK_TAGS:
            self._emit("\n")

    def handle_data(self, data):
        if self._skip == 0:
            self._out.append(re.sub(r"\s+", " ", data))


def html_to_text(markup: str) -> str:
    parser = _RenderedTextParser()
    parser.feed(markup)
    parser.close()
    lines = [re.sub(r" {2,}", " ", line).strip() for line in "".join(parser._out).split("\n")]
    out = []
    blank = False
    for line in lines:
        if not line:
            if out and not blank:
                out.append("")
            blank = True
        else:
            out.append(line)
            blank = False
    return "\n".join(out).strip() + "\n"


def fetch_page(api: Api, mirror_dir: Path, title: str, now=None) -> dict:
    """Render one page through action=parse and save it under rendered/."""
    now = time.time() if now is None else now
    data = api.get(
        action="query", prop="revisions", titles=title, redirects="1",
        rvprop="ids|timestamp",
    )
    query = data["query"]
    if not query.get("pages") or query["pages"][0].get("missing"):
        raise MirrorError(f'no wiki page named "{title}"; try: mirror.py search {title}')
    page = query["pages"][0]
    actual = page["title"]
    redirected_from = None
    for item in query.get("redirects", []):
        if item["to"] == actual:
            redirected_from = item["from"]
    rev = page["revisions"][0]
    parsed = api.get(
        action="parse", oldid=rev["revid"], prop="text",
        disableeditsection="1", disabletoc="1", disablelimitreport="1",
    )
    body = html_to_text(parsed["parse"]["text"])
    state = load_state(mirror_dir)
    name = state["pages"].get(actual, {}).get("file") or f"{base_name(actual)}.md"
    fields = [
        ("revision_id", rev["revid"]),
        ("revision_timestamp", rev["timestamp"]),
        ("retrieved", utc_iso(now)),
        ("rendered_from", "action=parse"),
        ("redirected_from", redirected_from),
    ]
    document = page_document(actual, fields, body)
    atomic_write(mirror_dir / "rendered" / name, document)
    return {"title": actual, "revid": rev["revid"], "timestamp": rev["timestamp"],
            "text": document, "file": mirror_dir / "rendered" / name}


# ---------------------------------------------------------------- search

def resolve_redirect(pages: dict, title: str):
    via = None
    for _ in range(5):
        info = pages.get(title) or {}
        target = info.get("redirect_to")
        if target and target in pages:
            via = via or title
            title = target
        else:
            break
    return title, via


def search_mirror(mirror_dir: Path, query: str, limit: int = 10) -> list:
    state = load_state(mirror_dir)
    pages = state["pages"]
    if not pages:
        raise MirrorError("mirror is empty; run: mirror.py refresh")
    tokens = [token for token in re.split(r"\s+", query.casefold()) if token]
    if not tokens:
        raise MirrorError("empty search")
    phrase = " ".join(tokens)

    ranked = []
    for title in pages:
        low = title.casefold()
        if all(token in low for token in tokens):
            rank = 0 if low == phrase else (1 if low.startswith(phrase) else 2)
            ranked.append((rank, len(title), title))
    ranked.sort()

    results = []
    seen = set()

    def add(title, match, snippet=None):
        resolved, via = resolve_redirect(pages, title)
        if resolved in seen:
            return
        seen.add(resolved)
        results.append({
            "title": resolved,
            "file": str((mirror_dir / "pages" / pages[resolved]["file"])),
            "match": match,
            "snippet": snippet,
            "via": via,
        })

    for _, _, title in ranked:
        add(title, "title")

    if len(results) < limit:
        body_hits = []
        for title, info in pages.items():
            if title in seen or pages[title].get("redirect_to"):
                continue
            path = mirror_dir / "pages" / info["file"]
            try:
                text = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            low = text.casefold()
            if all(token in low for token in tokens):
                score = sum(low.count(token) for token in tokens)
                position = low.find(tokens[0])
                snippet = re.sub(r"\s+", " ", text[max(0, position - 60):position + 100]).strip()
                body_hits.append((-score, title, snippet))
        body_hits.sort()
        for neg, title, snippet in body_hits:
            if len(results) >= limit:
                break
            add(title, f"body ({-neg} hits)", snippet)

    return results[:limit]


# ---------------------------------------------------------------- status

def status_text(mirror_dir: Path, now=None) -> str:
    now = time.time() if now is None else now
    state = load_state(mirror_dir)
    pages = state["pages"]
    redirects = sum(1 for info in pages.values() if info.get("redirect_to"))
    last = state.get("last_refresh_completed")
    lines = [
        f"mirror: {mirror_dir}",
        f"pages: {len(pages)} ({redirects} redirects, {len(pages) - redirects} articles)",
    ]
    if last is None:
        lines.append("last complete refresh: never (run: mirror.py refresh)")
    else:
        age = now - last
        stale = "yes, older than 7 days" if age >= STALE_SECONDS else "no"
        lines.append(f"last complete refresh: {utc_iso(last)} ({describe_age(age)} ago)")
        lines.append(f"stale: {stale}")
    if state.get("refresh_in_progress"):
        lines.append("refresh in progress or interrupted; run: mirror.py refresh to resume")
    lines.append(f"license: {LICENSE}")
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI

def build_parser():
    parser = argparse.ArgumentParser(description="Read-only mirror of the PoE2 wiki.")
    parser.add_argument("--mirror-dir", type=Path, default=DEFAULT_MIRROR_DIR,
                        help="mirror location (default: raw/official-wiki in this repo)")
    sub = parser.add_subparsers(dest="command", required=True)

    ref = sub.add_parser("refresh", help="download new and changed pages")
    ref.add_argument("--if-older-than", type=parse_age, metavar="AGE",
                     help="skip unless the last complete refresh is older than AGE (e.g. 7d)")
    ref.add_argument("--force", action="store_true", help="ignore --if-older-than")
    ref.add_argument("--limit", type=int, metavar="N",
                     help="testing only: first N titles; no deletions; not marked complete")

    sub.add_parser("status", help="show mirror size and age")

    srch = sub.add_parser("search", help="find pages by title, then by body text")
    srch.add_argument("terms", nargs="+")
    srch.add_argument("--limit", type=int, default=10)

    pag = sub.add_parser("page", help="render one page to readable text")
    pag.add_argument("title", nargs="+")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    mirror_dir = args.mirror_dir
    try:
        if args.command == "refresh":
            if args.limit is not None and args.limit < 1:
                raise MirrorError("--limit must be at least 1")
            api = Api(log=lambda message: print(message, file=sys.stderr))
            refresh(api, mirror_dir, limit=args.limit, if_older_than=args.if_older_than,
                    force=args.force, log=lambda message: print(message, file=sys.stderr))
        elif args.command == "status":
            print(status_text(mirror_dir))
        elif args.command == "search":
            results = search_mirror(mirror_dir, " ".join(args.terms), args.limit)
            if not results:
                print("no matches in the mirror; try the web (see references/web-fallback.md)")
            for number, item in enumerate(results, 1):
                print(f"{number}. {item['title']}  [{item['match']}]")
                if item["via"]:
                    print(f"   via redirect: {item['via']}")
                print(f"   file: {item['file']}")
                if item["snippet"]:
                    print(f"   ...{item['snippet']}...")
        elif args.command == "page":
            api = Api(log=lambda message: print(message, file=sys.stderr))
            result = fetch_page(api, mirror_dir, " ".join(args.title))
            sys.stdout.write(result["text"])
            print(f"saved: {result['file']}", file=sys.stderr)
    except MirrorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted; rerun the same command to resume", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
