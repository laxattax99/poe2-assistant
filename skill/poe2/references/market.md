# Market help (`market`)

Market help is a checklist. It names what to search for, which filters to set, suggested minimum values, and what to relax first. It gives prices only from `price.md`, with their age. It never runs a trade search unless `auto_search` is on (see `README.md`). It never opens a trade site page.

For a budget, or a found item's sell value, follow `price.md` (budget buying, selling a found item).

## Steps

1. Get the item category from the player. Use one row of `market-checklist.md`.
2. Get the stage: the Character's level or act, or the level or act in the question. Select the tab (`query.md`, section 1a). Use that tab only.
3. Read the tab's raw file in the Build Guide's raw directory (named under `Raw files` on its build page in `REPO/local/wiki/builds/`). Use its item rows for the category.
4. Fill the checklist row (see "Fill the row" below). Keep the table's column order.
5. Say what to relax first, using the row's `Relax first` cell. Tell the player each step you relax.
6. Read `wiki/concepts/trading.md` for the trade methods. Add its patch warning if it is still pre-1.0.
7. Cite the tab file and the wiki page you used.
8. If the player gave a budget, follow `price.md` (budget buying). Add each recommended item's price with its age.
9. If you build a trade search with `rare-pricing.md`, save it (`dashboard.md`, Saved Searches). Guide links from the tab are not built by you. Do not save them.

## Fill the row

Use the tab's item rows. The tab gives the item's stats. These are the guide's **targets**. A target is not a minimum. Say so in the answer: `The guide's values are targets, not minimums.`

- **Filters, in order.** Use the order in `market-checklist.md`. Use the item's stats for the filter values.
- **Target.** The item's value in the tab, for example `Max Life +140`.
- **Suggested minimum.** The assistant's suggestion. Label it: `Assistant suggestion, not from the guide.` The one rule: **75% of the target, rounded down to a whole number.** Example: Juggernaut Plate, Act 4 tab: Max Life +140 becomes 105. Fire Resistance +31% becomes 23%. Cold Resistance +31% becomes 23%. Armour +92% becomes 69%.
- **No number.** If the tab gives no number for a stat, write `Minimum: not in saved guide. Player sets.`
- **Only stats on the item.** Never add a stat the tab does not name.
- **Trade link.** The item's trade link is in the tab's Trade column. Include it, labelled `untested`. Do not open it. It has no level limit. Say so: `This guide link has no level limit.`

## Gear priority (what to buy first)

When the player asks what to buy first, use the stage tab's priority list. Start with the first item of that list. Name the next item after it.

If the list has a Giant's Blood or weapon note, follow it. Do not suggest a one-handed weapon for a stage that is not Acts 1 or 2, unless the stage tab names one.

## Check removals before you name an item

Before you name a specific item, check two places:

1. The Build Guide changelog in `overview.md`. Read the dated entries and their level ranges.
2. The `Conflict:` lines on the build page.

Rules:

- If the changelog removed the item for the player's stage, do not recommend it for that stage.
- Compare the stage, not the date. A removal for an endgame update does not apply to early leveling. Do not call the item wrong for an earlier stage.
- State the conflict in one line: `Conflict: <item> was removed in the <date> changelog for <stage>.`
- If the item is not clearly removed for the stage, name it and add the same line for the player to check.

## Output

1. First line: the category and the first filter.
2. The checklist row, filled. Target and suggested minimum for each filter.
3. `Relax first:` one line.
4. `Untested trade link:` one line per item named.
5. Sources: the tab file, the build page, and the stage used. Name the next tab.
