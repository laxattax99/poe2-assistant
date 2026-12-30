# Character (`character`)

A Character is the player's own in-game character. One Character is active at a time. Older Characters are kept.

## Files

- `REPO/local/characters/_template.md` is the template. Never edit it.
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
