# Character: <name>

Copy this file to `characters/<name-slug>.md` when the player names a new Character. Keep the file short. Fill only what the player has said. Leave other lines as `unknown`. The dashboard reads and writes the frontmatter, the Gems table and the currency lines (see `skill/poe2/references/dashboard.md`).

```yaml
---
name: <name>
status: active            # active | inactive (exactly one Character is active; see ACTIVE.md)
league: unknown          # league name for prices, e.g. Conquerors of Wraeclast; ask once if unknown
class: unknown
ascendancy: unknown
level: unknown           # player level; the dashboard stage follows it
act: unknown
build_guide: none         # path to the wiki build page, e.g. local/wiki/builds/<slug>.md
build_guide_tabs: none    # tabs captured for this Build Guide
currency_divine: unknown  # currency on hand: a number, or unknown
currency_exalted: unknown
currency_chaos: unknown
updated: YYYY-MM-DD
confidence: low           # low: player reported; medium: seen in a source
---
```

## Key gear

| Slot | Item | Notes |
|---|---|---|
| Weapon 1 | unknown | |
| Weapon 2 | unknown | |
| Helmet | unknown | |
| Body armour | unknown | |
| Gloves | unknown | |
| Boots | unknown | |
| Belt | unknown | |
| Rings | unknown | |
| Amulet | unknown | |

## Gems

One row for each gem the player has slotted. A row means slotted. Remove a row to unslot the gem.

- `Kind`: `skill` or `support`.
- `Under`: for a support, the skill it is slotted in. For a skill, `-`.
- `Level`: the gem level, or `unknown`.

| Gem | Kind | Under | Level | Notes |
|---|---|---|---|---|
| unknown | unknown | unknown | unknown | |

## Quest rewards

Recorded from chat only. The dashboard does not show this section.

| Act | Quest | Reward | Recorded |
|---|---|---|---|
| unknown | unknown | unknown | YYYY-MM-DD |

## Notes

- Reported by the player, YYYY-MM-DD: ...
