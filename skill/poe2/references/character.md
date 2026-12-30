# Character (`character`)

A Character is the player's own in-game character. One Character is active at a time. Older Characters are kept.

## Files

- `REPO/templates/local/characters/_template.md` is the template. Copy it. Never edit a template.
- `REPO/local/characters/<name-slug>.md` is one Character.
- `REPO/local/characters/ACTIVE.md` names the active Character with `active: <name-slug>`, or `active: none`.
- Characters are personal. They live only in `REPO/local/`. Run `python3 REPO/scripts/local_store.py init` before the first write.

## Create a Character

Create a new file only when the player names a Character. Copy the template and fill only what the player said. Leave other lines as `unknown`. Never invent values.

## Update a Character

- When the player mentions a change to level, act, gear, gems, or Build Guide, edit the file immediately.
- Then say the change in one line, for example: `Updated: level 12, act 1.`
- Set `confidence: low` for player-reported values. Add a note: `Reported by the player, YYYY-MM-DD.`
- Commit the file in `REPO/local/` with `character: <name-slug> update`. Stage only the files you changed.

## League

- The `league` line holds the league name, for example `Conquerors of Wraeclast`. Prices need it.
- If it is `unknown` and a price is needed, ask once in one line: `Which league do you play?`
- Save the answer as the player's report. Set `confidence: low`. Add: `Reported by the player, YYYY-MM-DD.`

## Ask first only for these

- Switching to a different Character.
- Switching to a different Build Guide.

Ask in one short question. Make the change only after a yes.

## Build Guide link

- The Character's `build_guide` line holds the build page path in `local/`, for example `local/wiki/builds/<guide-slug>.md`.
- The `build_guide_tabs` line lists the tabs captured for that guide.
- The pointer in `ACTIVE.md` must match the Character file.

## Gems and currency on hand

- When the player says a gem is slotted, add a row to `## Gems`. When the player says a gem is gone, remove its row. The row format is in `dashboard.md`.
- Set `Level` to the level the player gives. Use `unknown` if the player did not say.
- When the player gives currency on hand, set `currency_divine`, `currency_exalted` or `currency_chaos`. Use a number. Use `unknown` if not said.
- The dashboard changes the same lines. Read the file before you answer a leveling or budget question.

## Quest rewards and gear from chat

- When the player names a quest reward they took, add a row to `## Quest rewards`: act, quest, reward, and the date recorded. Say: `Recorded quest reward: <quest>.`
- When the player names gear for a slot, update that row in `## Key gear`. Keep Notes short. Say: `Updated: <slot>.`
- Record only what the player says. Set `confidence: low` on those lines. Add `Reported by the player, YYYY-MM-DD.`
- The dashboard does not show quest rewards or gear. Do not add them to the page.
