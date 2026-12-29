#!/usr/bin/env python3
"""Set up and fill local/, the personal part of the Knowledge Wiki.

Usage (run from anywhere; paths are resolved from this file):

    python3 scripts/local_store.py init        # create local/ from templates/local (idempotent)
    python3 scripts/local_store.py populate    # init, then fill local/ from git history (idempotent)
    python3 scripts/local_store.py populate --repo <dir> --target <branch>   # run against another checkout

local/ is its own git repository with no remote. The outer repository ignores it.
Nothing that already exists is overwritten. Standard library only.

populate reads two revisions from this repository's history:
  --base   the last commit that tracked the personal files (characters, Character pointer)
  --guides the last commit that tracked the ingested Build Guide pages and raw captures
Guide raw files come from --guides, because the saved clips were stripped of reader
comments in that commit. Running populate twice changes nothing the second time.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_REV = "32820f2"
GUIDE_REV = "25cedfa"
# Paths that belong in local/ when the guides revision has them and the tracked tree does not.
PERSONAL_PATHS = ("raw/build-guides/", "wiki/builds/", "wiki/sources/", "wiki/entities/", "wiki/answers/")
PERSONAL_CHARACTER_PATHS = ("characters/",)


def git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True)


def show(root, rev, path):
    """Bytes of path at rev, or None when the revision does not have it."""
    result = subprocess.run(["git", "-C", str(root), "show", f"{rev}:{path}"], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def tree_files(root, rev):
    result = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "--name-only", rev],
        check=True, capture_output=True, text=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def tracked_files(root, target):
    return set(tree_files(root, target))


def ensure_repo(local):
    local.mkdir(parents=True, exist_ok=True)
    if not (local / ".git").exists():
        git(local, "init", "-q")


def commit(local, message):
    """Commit staged-and-unstaged changes in local/. Does nothing when nothing changed."""
    git(local, "add", "-A")
    if not git(local, "status", "--porcelain").stdout.strip():
        return False
    ident = []
    if git(local, "config", "user.email", check=False).returncode != 0:
        ident = ["-c", "user.name=poe2-assistant local", "-c", "user.email=local@poe2-assistant.invalid"]
    subprocess.run(["git", "-C", str(local), *ident, "commit", "-q", "-m", message], check=True)
    return True


def copy_templates(root, local, actions, target):
    """Copy templates/local from the target revision. Never overwrites."""
    for path in sorted(tree_files(root, target)):
        if not path.startswith("templates/local/"):
            continue
        rel = path[len("templates/local/"):]
        dst = local / rel
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(show(root, target, path))
        actions.append(f"template {rel}")


def init_local(root=ROOT, target="HEAD"):
    local = root / "local"
    actions = []
    ensure_repo(local)
    copy_templates(root, local, actions, target)
    if commit(local, "local: initialize from templates"):
        actions.append("committed local: initialize from templates")
    return actions


def is_personal_log_entry(header, tracked_headers):
    return header not in tracked_headers


def log_entries(text):
    """Split a log into (header, block) pairs; each block starts with its '## [' header."""
    parts = re.split(r"(?m)^(?=## \[)", text)
    return [(part.split("\n", 1)[0], part.rstrip("\n") + "\n") for part in parts if part.startswith("## [")]


def index_lines(text):
    """(heading, line) pairs of an index file, in order."""
    heading, pairs = "", []
    for line in text.split("\n"):
        if line.startswith("## "):
            heading = line
        elif line.startswith("- ["):
            pairs.append((heading, line))
    return pairs


def insert_index_lines(text, pairs):
    for heading, line in pairs:
        if line in text or not heading:
            continue
        if heading + "\n" in text:
            text = text.replace(heading + "\n", heading + "\n\n" + line + "\n", 1)
    return text


def populate(root=ROOT, base=BASE_REV, guides=GUIDE_REV, target="HEAD"):
    local = root / "local"
    actions = []
    ensure_repo(local)

    # A personal path is one that the guides or base revision has and the tracked tree no longer has.
    tracked = tracked_files(root, target)

    # 1. Files from history. Never overwrite a file that exists.
    def put(rel, data, label):
        dst = local / rel
        if dst.exists():
            actions.append(f"kept {rel} (exists)")
        elif data is None:
            actions.append(f"no source for {rel} at {label}")
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            actions.append(f"wrote {rel} from {label}")

    for path in tree_files(root, base):
        if path.startswith(PERSONAL_CHARACTER_PATHS) and path not in tracked:
            put(path, show(root, base, path), base)
    for path in tree_files(root, guides):
        if path.startswith(PERSONAL_PATHS) and path not in tracked:
            put(path, show(root, guides, path), guides)

    # 2. Templates for anything still missing (after history, so history wins).
    copy_templates(root, local, actions, target)

    # 3. Personal log entries, appended once each.
    tracked_log = show(root, target, "wiki/log.md")
    tracked_headers = {h for h, _ in log_entries(tracked_log.decode("utf-8"))} if tracked_log else set()
    guide_log = show(root, guides, "wiki/log.md")
    if guide_log is not None:
        target_path = local / "wiki" / "log.md"
        log_text = target_path.read_text(encoding="utf-8")
        added = 0
        for header, block in log_entries(guide_log.decode("utf-8")):
            if not is_personal_log_entry(header, tracked_headers) or header in log_text:
                continue
            log_text = log_text.rstrip("\n") + "\n\n" + block
            added += 1
        if added:
            target_path.write_text(log_text, encoding="utf-8")
            actions.append(f"appended {added} log entries to local/wiki/log.md")

    # 4. Personal index lines under the heading they had in the tracked index.
    tracked_index = show(root, target, "wiki/index.md")
    tracked_lines = set(tracked_index.decode("utf-8").split("\n")) if tracked_index else set()
    guide_index = show(root, guides, "wiki/index.md")
    if guide_index is not None:
        pairs = [
            (heading, line)
            for heading, line in index_lines(guide_index.decode("utf-8"))
            if line not in tracked_lines
        ]
        index_path = local / "wiki" / "index.md"
        before = index_path.read_text(encoding="utf-8")
        after = insert_index_lines(before, pairs)
        if after != before:
            index_path.write_text(after, encoding="utf-8")
            actions.append("added personal lines to local/wiki/index.md")

    if commit(local, f"local: populate from history (base {base}, guides {guides})"):
        actions.append("committed local: populate from history")
    return actions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("init", "populate"))
    parser.add_argument("--repo", type=Path, default=ROOT, help="repository root (default: this checkout)")
    parser.add_argument("--base", default=BASE_REV, help="commit with the personal files")
    parser.add_argument("--guides", default=GUIDE_REV, help="commit with the guide pages and raw captures")
    parser.add_argument("--target", default="HEAD",
                        help="revision that decides what is tracked and supplies templates (default HEAD)")
    args = parser.parse_args(argv)
    if args.command == "init":
        actions = init_local(args.repo, args.target)
    else:
        actions = populate(args.repo, args.base, args.guides, args.target)
    print(f"local_store {args.command}: {len(actions)} action(s)")
    for action in actions:
        print("  " + action)
    return 0


if __name__ == "__main__":
    sys.exit(main())
