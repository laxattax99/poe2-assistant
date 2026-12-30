# Rare item pricing (`rare-pricing`)

Use this procedure for a rare item. Two jobs use it: pricing gear to sell, and buying a rare upgrade inside a budget. It uses the trade search link. It never estimates a price. A price comes only from listings the player reads or from a search that ran.

## Scope

- Rare items only. Uniques, currency, and gems use other references.
- Prices are asking prices, not sold prices. Say so in every answer.
- Do not keep a price history. Do not predict a price.

## Tools

- `python3 scripts/trade_link.py --league "<League>" --category <id> [--stat "<text>=<min>"]... [--max-price <n> --currency <exalted|chaos|divine>] [--max-level <n>]` prints one trade link.
- `--max-level <n>` keeps items whose level requirement is at most `n`. Use it for buying only (see below).
- `python3 scripts/trade_search.py` takes the same arguments. It runs one search and prints JSON. It is off unless `local/settings.json` has `"auto_search": true`. Exit 3 means off. Exit 1 means a stop (rate limit, 403, 429, or a bot check). Exit 2 means a bad argument.
- Category ids and stat texts: `scripts/data/trade_stats.json`.

## Steps: sell a rare

1. Get the League from the Character record. If it is missing, ask once and save it. Do not ask again.
2. Get the item: category, base, and stats with values. The player sends text or a screenshot.
3. Choose the 2 to 4 stats that drive the value. Use the Build Guide's priorities when the Character has one.
4. Set each minimum to about 85% of the rolled value, rounded down. Label it: `Minimum: assistant suggestion.`
5. Build the link with `trade_link.py`. Give the link to the player. Use only the stat texts from `trade_stats.json`. If a stat is unknown, use the nearest exact text or drop the stat. Tell the player each change.
5a. Save the link: run `dashboard.py save-search` with a short name, the filter summary and the link (`dashboard.md`, Saved Searches).
6. If `auto_search` is on, run `trade_search.py` with the same arguments. Exit 3 means off. Use the link only. Exit 1 means stop. Say: `Automatic search stopped: <reason>. Open the link.` Do not retry.
7. Ask the player for the cheapest listings. Accept typed prices or a screenshot. Read the listings as the player gives them.
8. Ignore outliers: drop any price over three times the median of the others. Say which prices you dropped.
9. Give two prices. Use the cleaned set:
   - Quick-sale: the lowest cleaned price.
   - Patient: the median of the cleaned prices.
10. Fewer than 3 usable listings: write `Low confidence: <n> listings.` Zero listings: say there is no price. Do not estimate one.
11. Widen or narrow if the result is wrong:
   - Fewer than 5 results at the minimum: lower the least important minimum by 10%. Rebuild the link.
   - More than 50 results: raise the most important minimum by 10%. Rebuild the link.
   - Stop after two changes. Say what changed and why.
12. Give the answer (see Output).

## Steps: buy a rare upgrade inside a budget

1. Get the budget and the currency. If the player names no split, use the two or three most important upgrades from the Build Guide's order. Divide the budget between them.
2. For each upgrade, use the steps above with `--max-price <share>` and `--currency <currency>`. The link cap is that item's share.
2a. Add `--max-level <Character level>` so the player can wear the item. If the Character's level is unknown, ask once. Selling searches never use `--max-level`.
2b. Save each link you build (step 5a of the sell steps, `dashboard.md`).
3. Each link has its cap. When you recommend a purchase, include its price, even if the player did not ask for prices. Keep the age on each price.

## Output

- First line: the recommendation. Example: `Sell: quick-sale 12 exalted, patient 18 exalted.`
- Then: `Asking prices, not sold prices.`
- Then: the stats used and the minimums. Mark each minimum as the assistant suggestion.
- Then: the trade link on its own line.
- Then: `Checked: <time>` for each price. Use the time the player gave the price. If unknown, use the current time.
- Then: `Low confidence:` if the data is thin. `Warning: prices older than 1 day.` if the player gave old prices.
- Then: what you dropped and what you widened or narrowed.

## ASD-STE100

- Use short sentences. Use the active voice.
- Do not use contractions.
- Use digits with units: `12 exalted`, `85%`.
- Use `can` for an option and `do not` for a prohibition.
