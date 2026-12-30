# PoE2 Assistant

A pi skill, `poe2`, that answers Path of Exile 2 questions about your build, leveling, skills, the market, and any other PoE2 topic. It reads a Knowledge Wiki first, then a local copy of the Official Wiki, then the web, and cites its sources.

The wiki follows the LLM Wiki pattern. Its rules are in `SCHEMA.md`. Terms are in `GLOSSARY.md`.

## Layout

- `wiki/`: the general Knowledge Wiki (sourced game knowledge only). Start at `wiki/index.md`.
- `local/`: your personal folder, gitignored. It is its own git repository with no remote. It holds Characters, Build Guide captures and pages, saved answers, and its own `wiki/index.md` and `wiki/log.md`. It is created by `scripts/local_store.py init`.
- `raw/`: sources, never edited. `raw/official-wiki/` is the Wiki Mirror (gitignored). `raw/web/` holds saved web pages.
- `templates/local/`: the starting files for `local/`.
- `SCHEMA.md`: page types, where each kind of page goes, and the ingest, query and lint workflows.
- `skill/poe2/`: `SKILL.md` is the router. `references/` holds one procedure per file.
- `scripts/`: `mirror.py` (Wiki Mirror), `import_mobalytics.py` (Build Guide import), `local_store.py` (set up and fill `local/`), `prices.py` (poe.ninja prices), `dashboard.py` (optional web page).

## Install (instructions for an agent)

Repository: https://github.com/laxattax99/poe2-assistant

If the person gave you this repository link and asked you to set it up, follow these steps in order. Ask the person before any step marked **ask**. Do not overwrite or delete an existing file, folder or link without asking.

1. **Ask** the person:
   - Which agent harness they use. Examples: pi, or another agent.
   - Where that harness loads skills from, if it has a skills folder. If they do not know, ask them to check that harness's documentation.
   - Where to clone the repo. Suggest `~/poe2-assistant`.
   - Whether to set up the Wiki Mirror now, and from the snapshot or a full download (step 7).
2. **Check prerequisites.** Run `git --version` and `python3 --version`. You need git and Python 3. The repo uses only the Python 3 standard library. If either is missing, stop and tell the person.
3. **Clone** the repo: `git clone https://github.com/laxattax99/poe2-assistant <clone-dir>`. If `<clone-dir>` already exists, **ask**. If it already is this repo, use it.
4. **Set the repo root.** `<repo>` is the clone directory. It contains `skill/poe2/SKILL.md`, `scripts/` and `wiki/`. Use absolute paths for `<repo>` from here on.
   Then create the personal folder: `python3 <repo>/scripts/local_store.py init`. It creates `<repo>/local/` from `templates/local/`. It never overwrites a file, and it is safe to run again.
5. **Link the skill** (only if the harness has a skills folder):
   1. The skill folder is `<repo>/skill/poe2`.
   2. **Ask** for the harness's skills folder. Then run `ln -s <repo>/skill/poe2 <skills-folder>/poe2`.
   3. Link the folder. Do not copy it. `SKILL.md` finds the repo by resolving the link. A copy breaks that lookup.
   4. If `<skills-folder>/poe2` already exists, **ask**. Do not overwrite it.
   5. If the harness cannot follow symbolic links, **ask** the person. Do not copy the folder.
   6. **Windows.** Create a directory junction, which needs no admin rights and does not copy: `mklink /J "<skills-folder>\poe2" "<repo>\skill\poe2"` in Command Prompt. Do not use `ln -s` in Git Bash: without symlink rights it can silently copy the folder. `SKILL.md` resolves the junction with `os.path.realpath`, which Python documents as resolving junctions on Windows (3.8+), so the repo lookup still works.
   7. **Verify the link.** In Command Prompt, `dir /AL "<skills-folder>"` must list `poe2` marked `<JUNCTION>` or `<SYMLINKD>`. A copy appears as a plain folder. On macOS and Linux, `ls -ld <skills-folder>/poe2` must start with `l`.
   8. On Windows the Python command may be `python`, not `python3`. Use whichever runs `--version` as Python 3.
6. **No skills support.** If the harness has no skills folder, read `<repo>/skill/poe2/SKILL.md` and follow it in each session. Its route table names the reference files. Read them with absolute paths under `<repo>`. The repo root is three folders above `SKILL.md`.
7. **Check the Wiki Mirror.** Run `python3 <repo>/scripts/mirror.py status`.
   - If it reports a last complete refresh, the mirror is set up. Go on to step 8.
   - If it says `never`, the Wiki Mirror is empty. **Ask** the person before any download. Offer the snapshot first, then the full download.
   - **Snapshot (preferred):** a copy of the Official Wiki, taken 2026-12-29, published as a release asset (about 6 MB).
     1. Download: `curl -fL -o /tmp/official-wiki-snapshot.tar.gz https://github.com/laxattax99/poe2-assistant/releases/latest/download/official-wiki-snapshot.tar.gz`
     2. **Ask** before extracting if `<repo>/raw/official-wiki/` already exists. Never extract over an existing mirror without asking. Otherwise extract into `raw/`: `tar -xzf /tmp/official-wiki-snapshot.tar.gz -C <repo>/raw/`. This creates `<repo>/raw/official-wiki/`.
     3. Run `python3 <repo>/scripts/mirror.py status`. It must report 9202 pages.
     4. Update to the current wiki: `python3 <repo>/scripts/mirror.py refresh --force`. It fetches only changed pages. It still checks every page's revision, so it takes a while, but much less than a full download.
   - **Full download (fallback):** use this if the snapshot cannot be fetched or extracted. Run `python3 <repo>/scripts/mirror.py refresh --force`. The first run takes several minutes. It sends one request per second, and it waits as long as the server's `Retry-After` asks.
   - If a run stops, run the same command again. It resumes.
   - Run one refresh at a time. If it fails twice in a row, stop and tell the person.
8. **Run the offline tests.** Run `python3 -m unittest discover -s <repo>/tests -p 'test_*.py'`. The result must end with `OK`.
9. **Prove the setup works.** Ask the agent: "What is the current Path of Exile 2 patch?" The answer must be 1.0.1, with the source `wiki/concepts/patch-history.md`. This question needs no Character and no Build Guide.
10. **Expected state.** A fresh clone has no active Character. `local/characters/ACTIVE.md` says `active: none`. This is normal. To save a Build Guide, see `skill/poe2/references/save-build.md`. Save only after the person says yes.

Nothing in these steps pushes to a remote or publishes anything.

## Update

To get the latest skill and scripts, an agent runs these steps. Do not ask before a pull unless local edits block it.

1. Run `git -C <repo> pull`.
2. The skill folder is linked (Install step 5), so the harness picks up the new `SKILL.md` and references without a copy. Start a new session so the harness reloads the skill.
3. Run `python3 -m unittest discover -s <repo>/tests -p 'test_*.py'` again. The result must end with `OK`.

A pull does not touch `local/`, which is gitignored and has no remote. Characters and Build Guides stay as they are.

## Save a build guide (browser save)

This is the way to save a Mobalytics guide. One save covers all nine tabs:

1. Open the guide page in your browser.
2. Save it with **File > Save Page As** (or Cmd+S), format **"Webpage, HTML Only"**.
3. Ask the skill to save it, and give the file path, for example: `save-build from ~/Downloads/<name>.html`.

The skill confirms the guide title and slug first. It then runs `scripts/import_mobalytics.py` on the file and writes `local/raw/build-guides/<guide-slug>/<date>-full/`. It does not connect to the internet. The guide stays in `local/`, which is not published.

If the importer refuses the page, or for other sites, clip instead: clip each tab to markdown with Obsidian Web Clipper, or copy the tab text, and ask the skill to save each clip with `save-build`. One clip covers one tab. The skill strips reader comments from a clip before it saves it.

## Prices (poe.ninja)

`scripts/prices.py` reads current prices from poe.ninja for currency, essences, fragments, uncut gems, runes, and uniques. It uses the undocumented poe.ninja API, which can change. It fetches a price only when a question needs one, and it reuses each category for one hour. Every price shows its age. Thin data is marked `Low confidence`. Data older than one day gets a warning. A missing price is never estimated.

- Set the league in the Character file. Without it, the assistant asks once.
- Try it: `python3 scripts/prices.py rates --league "<name>"`.
- The cache is in `local/cache/prices/`. It is not committed and not part of the wiki.
- No price history is kept. Prices never go into the wiki.

### auto_search (off by default)

`auto_search` lets the assistant run a trade search for rare items on its own. It is off by default. The site's terms of use ban automated software. If you turn it on, you do so at your own risk: the site can restrict your access.

To turn it on, create `local/settings.json` with this content:

    {"auto_search": true}

To turn it off, set the value to `false` or delete the file. A missing file or key means off.

## Dashboard (optional)

A web page for the active Character: Leveling, Trade searches, and Prices & budget. The assistant works without it. The page opens only when you ask.

- Ask the assistant to open the dashboard. It starts the page and gives you the link.
- Or start it yourself: `python3 scripts/dashboard.py serve`. Press Ctrl+C to stop it.
- The page listens on 127.0.0.1 only. It reads and writes the same files in `local/` as the assistant. Nothing is published.
- WSL: the assistant can run in WSL while the browser runs on Windows. WSL2 forwards `localhost` to Windows, so open the link in your Windows browser. If no browser opens, use the link the command prints.
- The page needs no install. It uses only the Python standard library.

## Tests

All tests run offline, for the Wiki Mirror tool, the Build Guide importer, the local folder setup, prices and the dashboard. Run from the repo root:

    python3 -m unittest discover -s tests -p 'test_*.py'

## Content license

Wiki Mirror pages are copies of the Path of Exile 2 Wiki (poe2wiki.net), licensed CC BY-NC-SA 3.0. The release snapshot, taken 2026-12-29, carries the same license and a `NOTICE.txt` with the source and attribution. Its pages are the same copies, so the same license applies. The tracked Knowledge Wiki pages that quote or summarize them follow the same license.

Build Guides, Characters and saved answers live in `local/` and are not published. Their authors' terms apply to any guide text you save.
