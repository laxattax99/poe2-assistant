# Refresh the Wiki Mirror (`refresh`)

The mirror is a read-only copy of the Official Wiki in `REPO/raw/official-wiki/`. It is gitignored. Only `scripts/mirror.py` writes to it.

## When to refresh

- The player says there is a new patch: run the forced refresh below.
- The mirror is older than seven days: run the age-limited refresh below. A query does this automatically (see `query.md`, step 0).
- The player asks for a refresh: run the forced refresh.

## Commands

    python3 REPO/scripts/mirror.py status
    python3 REPO/scripts/mirror.py refresh --if-older-than 7d
    python3 REPO/scripts/mirror.py refresh --force

- `status` shows page count, last complete refresh, and whether it is stale.
- `--if-older-than 7d` does nothing when the last complete refresh is newer than seven days.
- `--force` runs the full check now. It downloads only changed pages and removes deleted ones.
- The first run downloads everything. It takes several minutes at the normal pace. Ask the player before the first full run. Run it in the foreground. Do not start it in the background.
- If a run stops, run the same command again. It resumes.

## After a refresh

1. Read the refresh summary. Tell the player the counts in one line.
2. Find wiki pages whose `patch` is older than the new patch. Add `> Patch warning:` under the title. Do not recheck every page.
3. Commit any wiki page you changed. Stage only those files. Never push.
4. Append `## [YYYY-MM-DD] refresh | Wiki Mirror <patch>` to `REPO/wiki/log.md`, then commit it with the same change.

## Do not

- Do not edit or delete files in `raw/official-wiki/` by hand.
- Do not refresh with `--limit`. That option is for testing only.
