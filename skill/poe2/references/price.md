# Prices (`price`)

Prices come from poe.ninja only. Run `scripts/prices.py`. Never give a price from memory.

## Scope

Read this file for:

- What an item costs.
- What to buy with a budget.
- Whether a found item is worth selling.
- The seven-day trend.

poe.ninja has no rare item prices. Price a rare only with `rare-pricing.md`, which uses a trade search link. Never use `prices.py` for a rare.

Do not add prices to gameplay or mechanics answers.
Add prices unasked when you recommend buying something that has a price.

## League

1. Run `python3 REPO/scripts/prices.py rates`. With no `--league`, it reads the league from the active Character.
2. If it exits 2 with `league is not set`, ask once in one line: `Which league do you play?`
3. Save the answer to the Character file's `league` line. Follow `character.md`.
4. Run the command again with `--league "<name>"` when you need the name for this answer.

## Commands

Run these with absolute paths under REPO. Each command prints its age.

| Question | Command |
|---|---|
| Divine, exalted, chaos rates | `python3 REPO/scripts/prices.py rates` |
| Price of one or more items | `python3 REPO/scripts/prices.py price "<name>" ...` |
| Price of an item in one category | `python3 REPO/scripts/prices.py price "<name>" --category <Category>` |
| Top items in one category | `python3 REPO/scripts/prices.py list <Category> --limit 20` |
| Categories | `python3 REPO/scripts/prices.py categories` |
| Cache ages | `python3 REPO/scripts/prices.py status` |
| Machine-readable answer | add `--json` to `price` or `list` |

Categories read: Currency, Fragments, Essences, UncutGems, Runes, Abyss, Ritual, Expedition, Idols, Breach, Delirium, SoulCores (exchange). UniqueWeapons, UniqueArmours, UniqueAccessories, UniqueFlasks, UniqueJewels (uniques).

Without `--category`, `price` searches in the order the script lists. Add `--category` when you know the category. It is faster.

## Freshness and cache

- Prices are fetched only when a question needs one.
- A category is reused for 1 hour. Then the next question fetches it again.
- Use `--refresh` only when the player asks for the latest price.
- If a fetch fails, the script shows cached data with a warning line: `Fetch failed:`.
- Data older than 1 day gets a warning line: `WARNING: data is ... old`. Say it before the price.
- The cache is in `REPO/local/cache/prices/`. Never copy it to the wiki.

## Thin-data rule

The script marks a price `Low confidence` with its reason when either is true:

- A unique has fewer than 10 listings.
- A currency, essence, rune, gem or other exchange line has a reported volume under 1% of the category median.

The unit of poe.ninja's `volumePrimaryValue` is not confirmed. Its documentation does not say it. The rule uses a ratio to the category median, so the unit does not matter. Do not describe the volume in divine. Say `reported volume` only.

Print the `Low confidence` line in the answer. Do not drop the price.

## Missing prices

- If the script reports `Not found`, say the price is not in poe.ninja's data for the categories searched.
- Never estimate a missing price. Never use a price from another league.
- Never fill a gap with a price from memory.

## Trend

- Report the `7-day change` line as given. Write it as a fact.
- Never predict a future price. Do not write "will rise" or "will fall".

## Answer format

Follow `ste100.md`. Lead with the answer.

1. First line: the answer or the recommendation.
2. For each price: the item name, the value in divine, exalted and chaos, the age, and any `Low confidence` or warning line.
3. `7-day change:` one line, as reported.
4. `Source: poe.ninja <Category> overview, league <name>, fetched <time UTC>.`

Use these words for prices:

- Use `asking price` for a rare item's price. A rare has no sale price until someone buys it.
- Use `price` for a currency, essence, rune, gem or unique line.

## Budget buying

Use this order. Follow `market.md` for the gear order and `market-checklist.md` for filters.

1. Get the budget and its currency.
   - If the player gives a budget, use it.
   - If the player gives none, use the currency on hand from the Character file: `currency_divine`, `currency_exalted`, `currency_chaos` (see `dashboard.md`). Total it in divine with the rates from the Currency overview: divine + exalted / exalted rate + chaos / chaos rate. Say the total in one line.
   - If all three are `unknown` and the player gives no budget, ask once.
   Get the Character's level from its `level` line. If it is unknown, ask once: `What level is the Character?`
2. Get the stage tab (`query.md`, section 1a) and its gear priority list.
3. Skip each upgrade the Character already has. A gear slot with a real item is already covered.
4. Take the next upgrades in the guide's order.
   - If the player names a count, use that count. Example: `50 exalted across three upgrades`.
   - If the player names no count, use the two or three most important upgrades.
5. Split the budget across the chosen upgrades. Split evenly unless the player asks otherwise. Show each share in the currency and in divine.
6. Price each unique or material with `prices.py price`. Keep only the items that fit their share.
7. For each rare, use the rare pricing procedure in `REPO/skill/poe2/references/rare-pricing.md`. Give a search link with `--max-price` set to that item's share and `--max-level` set to the Character's level. Its link is `untested`. Save the link (`dashboard.md`, Saved Searches).
   A Build Guide link has no level limit. Say so: `This guide link has no level limit.`
8. Do not run `REPO/scripts/trade_search.py` unless the player turns on `auto_search`. See `REPO/README.md`.
9. Include the price of each recommended item, with its age.

Example split: `50 exalted across three upgrades: 17 exalted each. Upgrade A: ...`

Inference: say `Inference:` before a recommendation that depends on an unverified guess.

## Selling a found item

1. A unique: use `prices.py price "<name>"` and show the value, listings and age.
2. A rare: follow `rare-pricing.md`. Selling searches do not apply `--max-level`. The player sends stats or a screenshot. Give the trade search link. The player sends back cheap prices. Then give two prices:
   - Quick-sale price: a price just under the cheapest listings.
   - Patient price: a price near the middle of the listings.
   Label both as `asking price`. Never say what the item will sell for.
3. Say the price is data from listings, not a sale.

## Price Watchlist

- After a price answer, add each priced item with `dashboard.py watch-add --source question` (`dashboard.md`).
- When the player asks about gear or budget for the current stage, add the stage tab's priced items with `--source stage`.
- Add only names. Never add a price value to the watchlist.

## Sources

Name in each answer:

- The poe.ninja category and league.
- The fetch time in UTC.
- `Source: poe.ninja (undocumented API), <category>, <league>, <time>`.
