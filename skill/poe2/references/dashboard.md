# Dashboard (`dashboard`)

The dashboard is an optional web page for the active Character. It shows leveling, saved trade searches, and prices with a budget. The assistant stays the brain. The skill works without the dashboard. Open the page only when the player asks.

The page and the assistant use the same files in `REPO/local/`. Nothing is copied. Changes on the page are saved at once and committed in `local/`.

## Open it

When the player asks to open the dashboard, at any point in a conversation:

1. Make the folder for the log: `mkdir -p REPO/local/cache`.
2. Start the server in the background, with absolute paths:

       nohup python3 REPO/scripts/dashboard.py serve > REPO/local/cache/dashboard.log 2>&1 &

3. Wait one second. Read `REPO/local/cache/dashboard.log`. It has a line `Dashboard: http://127.0.0.1:8765/`.
4. Tell the player the link in one line: `Dashboard: <URL>. In WSL, open this link in your Windows browser.`
5. If the log says `cannot listen`, the dashboard is already running. Give the same link.

The player can also start it. The command is `python3 REPO/scripts/dashboard.py serve`. Press Ctrl+C to stop it.

## Mention once

- In the first answer of a conversation, add one line: `A dashboard is available. Ask me to open it.`
- Never mention the dashboard again in that conversation. Never nag.

## What the page shows

- Only the active Character. With no active Character, the page says: `No active Character. Tell the assistant about your character.`
- Leveling: the level box, the current stage from the level, the next stage, the gems for the stage, the next stage's gems, and other gems.
- Trade searches: the Saved Searches for the Character.
- Prices & budget: currency on hand, the rates, the watchlist with prices, their ages and whether each item is affordable.

The page does not show the character sheet, quest rewards, gear, or a chat. It does not create a Character. It does not edit a filter. It does not switch the active Character.

## Files

| File | Who writes it | Page | Notes |
|---|---|---|---|
| `local/characters/<slug>.md` | Assistant and page | Reads. Writes level, currency, and gem rows. | Single source for level, gems, currency and quest rewards. |
| `local/wiki/builds/<guide>.gems.json` | Assistant | Reads | Stage Gem List. See below. |
| `local/trade/searches.json` | Assistant (`save-search`) | Reads. Deletes rows. | Saved Searches. |
| `local/prices/watchlist.json` | Assistant (`watch-add`) | Reads. Removes rows. | Price Watchlist. |
| `local/cache/prices/` | `scripts/prices.py` | Reads. Refresh button fetches. | Price cache. |

## Gems in the Character file

The `## Gems` table lists every gem that the player has slotted. A row means slotted. Remove a row to unslot the gem.

| Column | Value |
|---|---|
| Gem | The exact in-game name. |
| Kind | `skill` or `support`. |
| Under | For a support, the skill it is slotted in. `-` for a skill. |
| Level | The gem level, or `unknown`. |
| Notes | Free text. Keep it short. |

When the player says a gem is slotted, add a row. When the player says a gem is gone, remove its row. Use the level the player gives. If the level is not known, write `unknown`.

## Stage Gem List (first use)

The Stage Gem List is a per-stage list of skill gems and their supports for one Build Guide. The page needs it for the Leveling tab. Build it when the dashboard or a leveling question needs it and the file is missing.

Check first: run `python3 REPO/scripts/dashboard.py gems-check REPO/local/wiki/builds/<slug>.gems.json`. If it prints `ok`, the list exists. Do not rebuild it. If the file is missing, build it.

Build it:

1. Read the Character file. Get `build_guide`. Its slug is the file name without `.md`.
2. Read the build page `REPO/local/wiki/builds/<slug>.md`. Its `Raw files` line names the raw directory.
3. For each stage tab in that directory, read its `## Skill gems` section. The stage ids are:

   | Tab file | Stage id |
   |---|---|
   | `01-act-1.md` | `act-1` |
   | `02-act-2.md` | `act-2` |
   | `03-act-3.md` | `act-3` |
   | `04-act-4.md` | `act-4` |
   | `05-act-5-6.md` | `act-5-6` |
   | `06-lvl-75.md` | `lvl-75` |
   | `07-lvl-80.md` | `lvl-80` |
   | `08-85-update.md` | `update-85` |
   | `09-90-update.md` | `update-90` |

4. Write a JSON file in a temporary folder, outside the repo. Use this shape:

       {
         "schema": 1,
         "guide": "<slug>",
         "built": "YYYY-MM-DD",
         "source": "raw/build-guides/<guide-dir>/<date>-full",
         "stages": {
           "act-1": {"skills": [{"name": "<skill>", "supports": ["<support>", "<support>"]}]},
           "act-2": {"skills": []}
         }
       }

5. Use only gem names the tab names. Never invent a gem. A stage with no skill gems gets `"skills": []`. Leave out a stage id when its tab is missing.
6. Run `python3 REPO/scripts/dashboard.py gems-check <file>`. Fix the file until it prints `ok`.
7. Run `python3 REPO/scripts/dashboard.py gems-save <file>`. The command writes `local/wiki/builds/<slug>.gems.json` and commits it.
8. Tell the player in one line: `Stage Gem List built for <slug>: <n> stages.`

The Stage Gem List is the guide's gem plan. It is not the Character. The Character holds what the player has.

## Saved Searches

Every trade search the assistant builds is saved. This covers each link from `rare-pricing.md`, and each link from `trade_link.py` in any answer. Guide links from a tab are not saved.

Run, with absolute paths:

    python3 REPO/scripts/dashboard.py save-search --name "<short name>" --summary "<short filters>" --link "<link>"

- `--name`: what the search is for, for example `Amulet, life and resists`.
- `--summary`: the main filters in one line, for example `Amulet; Max Life 105+; Fire Res 23%+; level 12`.
- `--link`: the full link. It must start with `https://pathofexile2.com/trade/search/poe2/`.
- `--league`: optional. The Character league is the default.

The command saves to the active Character and commits. If it prints `error`, tell the player and keep the link in the answer.

Rules:

- Rerun means the player opens the link again. Do not run a search again on your own.
- Automatic trade search stays off. Never turn on `auto_search`.
- Never open the trade site yourself.
- The page never edits a filter. To change a search, build a new one and save it.

## Price Watchlist

The watchlist holds items the player needs prices for. The page shows each price and its age, and whether the player can afford it.

Add items:

    python3 REPO/scripts/dashboard.py watch-add "<name>" ["<name>" ...] [--category <Category>] --source <stage|question>

- `--source question`: the player asked for the price. Use this after a price answer.
- `--source stage`: the item is a priced upgrade in the Build Guide's current stage tab. Use this when the player asks about gear or budget for a stage.
- `--category`: the price category, when you know it (for example `Currency`, `UniqueArmours`). Leave it out otherwise.

Remove an item when the player asks:

    python3 REPO/scripts/dashboard.py watch-remove "<name>"

The page also removes rows. Add only names that the player or the stage tab gave.

## Currency on hand

The Character file has `currency_divine`, `currency_exalted` and `currency_chaos`. `unknown` means the player did not say. A number is the amount on hand.

- Budget advice in chat uses this total. See `price.md`.
- The player can change these on the page. Read the Character file before a budget answer.
- If the player gives a new amount in chat, change the Character file and say `Updated: currency on hand`.

## Prices refresh

The Refresh prices button on the page runs the same poe.ninja lookup as `scripts/prices.py`. The page reads the cache when it opens. It does not fetch by itself. Use `price.md` for price answers in chat.

## Do not

- Do not edit the JSON stores by hand. Use the commands above.
- Do not change the `ACTIVE.md` pointer. Switching Character asks the player first (`character.md`).
- Do not show quest rewards or gear on the page. Record them in chat (see `character.md`).
- Do not give playstyle tips as part of the Stage Gem List or the Leveling tab. The list holds gem names only.
