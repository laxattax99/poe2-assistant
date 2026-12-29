# Web fallback (when the wiki and mirror lack the answer)

Use this only after the wiki, Character, Build Guide, and Wiki Mirror fail to answer.

## Search

- Use the web search tool available in this session.
- Prefer poe2wiki.net pages and the official Path of Exile 2 site for patch notes.
- Prefer sources that allow automated reading.

## Do not

- Do not request maxroll.gg. Its robots.txt prohibits automated extraction.
- Do not request mobalytics.gg. It blocks scripts. Ask the player for a clip instead.
- Do not bypass a bot check or imitate a browser. If a site blocks you, say so.
- Do not answer from memory. If the search fails, say: "I cannot confirm this from a source."

## Cite and label

- Cite each fact: `Source: <title>, read <YYYY-MM-DD>, <URL>`.
- Label information from outside the Official Wiki: `Web source, not checked against the Official Wiki.`
- Label uncertain facts and facts from an older patch.

## Save (when the answer is useful)

- Save the text you read to `REPO/raw/web/<slug>-<YYYY-MM-DD>.md`, with the URL at the top. Do not edit it afterwards.
- Write a source page in `REPO/wiki/sources/` and link it from the matching concept or entity page.
- Update `REPO/wiki/index.md`, append a `query` log entry to `REPO/wiki/log.md`, and commit in this repo. Stage only those files. A web fact that is tied to the player's Character or Build Guide goes to `REPO/local/wiki/` instead.
