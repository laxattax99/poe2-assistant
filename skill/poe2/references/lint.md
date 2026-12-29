# Lint the wiki (`lint`)

Check both Knowledge Wikis against `REPO/SCHEMA.md`: the tracked `REPO/wiki/` and the personal `REPO/local/wiki/`. Fix what is safe to fix. Report the rest.

## Checks

1. **Frontmatter.** Every page under `wiki/` and `local/wiki/` (sources, entities, concepts, builds, answers) has `title`, `type`, `sources`, `patch`, `updated`, and `confidence`.
2. **Index.** Every page has one line in its own layer's `index.md`. Every index line points to a page that exists.
3. **Links.** Every relative link resolves to a file. Find links with `grep -o '](\.[^)]*)' <file>`. Paths inside `local/` pages are relative to `local/`.
4. **Patch.** Each `patch` is either the current patch or carries a `Patch warning:` line. Current patch: 1.0.1.
5. **Orphans.** Every page has at least one inbound link from another page or from its index.
6. **Conflicts.** Pages on the same subject agree, or carry a `Conflict:` line.
7. **Log.** Every entry in `wiki/log.md` and `local/wiki/log.md` starts `## [YYYY-MM-DD] ingest|query|lint|refresh | Title`.
8. **Raw.** Nothing in `REPO/raw/` or `REPO/local/raw/` was edited. Check with `git -C REPO log --oneline -- raw/` and `git -C REPO/local log --oneline -- raw/`.
9. **Characters.** `REPO/local/characters/ACTIVE.md` names a file that exists, or `none`.
10. **Separation.** The tracked `wiki/index.md` and `wiki/log.md` mention no Build Guide, Character, or saved answer. No tracked page links into `local/`.

## Output

List each finding with its file path. Mark it `fixed` or `needs decision`.

## Commit

Append `## [YYYY-MM-DD] lint | <scope>` to the log of each layer you checked. Commit in each repo separately with `wiki: lint <scope>`. Stage only the files you changed. Never push.
