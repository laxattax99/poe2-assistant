# Answer a PoE2 question

## 0. Check the mirror

Run `python3 REPO/scripts/mirror.py status`.

- If it says `stale: yes`, run `python3 REPO/scripts/mirror.py refresh --if-older-than 7d` in the foreground. Tell the player in one line that the Wiki Mirror is refreshing.
- If it says `never`, do not start a refresh. The first full download takes several minutes. Tell the player the Wiki Mirror is empty, and ask before you run `refresh`. Continue with the other sources in the meantime.
- Otherwise continue.

## 1. Query order

Stop at the first source that answers the question.

1. **Active Character.** Read `REPO/local/characters/ACTIVE.md`. If it says `active: none`, there is no Character. Do not invent one. Use the level or act the player gives in the question (section 1a).
2. **Active Build Guide.** Read the Character file's `build_guide` line.
   - If there is no active Character and exactly one Build Guide is saved, use that guide. Say which guide you used.
   - If the Character's `build_guide` line says `none`, say: "No Build Guide is saved." Do not invent build choices.
3. **Wiki indexes.** Read both `REPO/wiki/index.md` (general) and `REPO/local/wiki/index.md` (personal). Then read the pages they point to.
4. **Wiki Mirror.** Run `python3 REPO/scripts/mirror.py search <terms>`. Then run `python3 REPO/scripts/mirror.py page "<Title>"` for the best hit. The output gives the revision id and date.
5. **Web.** Follow `web-fallback.md`.

## 1a. Stage first (gear, gem, passive and market advice)

Before any gear, gem, passive or market advice:

1. **Find the level or act.** Use the active Character's level or act. If there is no Character, use the level or act in the question. If neither exists, ask in one line: "What level or act are you on?" Then give the part of the answer that does not depend on the stage.
   A gem level, drop level or item level is not the Character's level. Never pick a tab from one. A question about a level 11 gem does not say the Character's level.
2. **Select the tab.** Use the highest tab that starts at or below the level, or the act's tab:

   | Level or act | Use tab | Next tab |
   |---|---|---|
   | Act 1, or level 1-13 | Act 1 (`01-act-1.md`) | Act 2 |
   | Act 2, or level 14-27 | Act 2 (`02-act-2.md`) | Act 3 |
   | Act 3, or level 28-39 | Act 3 (`03-act-3.md`) | Act 4 |
   | Act 4, or level 40-49 | Act 4 (`04-act-4.md`) | Act 5/6 |
   | Act 5 or Act 6, or level 50-74 | Act 5/6 (`05-act-5-6.md`) | Lvl 75 |
   | Level 75-79 | Lvl 75 (`06-lvl-75.md`) | Lvl 80 |
   | Level 80-84 | Lvl 80 (`07-lvl-80.md`) | 85 Update |
   | Level 85-89 | 85 Update (`08-85-update.md`) | 90 Update |
   | Level 90 and up | 90 Update (`09-90-update.md`) | none |

   The Build Guide's build page (`REPO/local/wiki/builds/<guide-slug>.md`) names its raw directory under `Raw files`.

3. **Use that tab first.** Its gear table, priority list, gem list and notes come first. Mention the next tab in one line.
4. **Shared notes apply to their stage only.** A note that names a stage (for example `Act 1-2: ...`) applies only to that stage. Do not give it for any other level.
5. **Name the tab in the answer.** Example: `Stage: Lvl 75 tab (level 77). Next tab: Lvl 80.`

## 1a-2. Leveling and gems

For a leveling, gem or build-progress question:

1. Read the Character's `## Gems` table and its level. The table lists the gems the player has slotted.
2. Read the Stage Gem List for the Build Guide (`local/wiki/builds/<slug>.gems.json`). If it is missing, build it (`dashboard.md`, Stage Gem List).
3. Recommend from the gems the player has. Name the gems and supports still missing for the stage. Do not add playstyle tips to the answer.

## 1b. Prices

- A price question, or a purchase recommendation, follows `price.md`.
- Add a price to a purchase recommendation even when the player did not ask. Use the age rule in `price.md`.
- Never add a price to a gameplay or mechanics answer.

## 2. Missing tab or missing guide

- The Build Guide is saved as one import with all its tabs. Only name a tab as missing if the wiki build page marks it missing.
- If no Build Guide is saved, say so. Give only general Official Wiki facts, and label them general.

## 2a. No direct answer: infer or refuse

1. **Direct answer.** If a source gives the answer, give it. Cite it.
2. **Inference.** If no source gives the answer, but a source strongly points to one, recommend it. Label it `Inference:` and give the reason in one line. Example: `Inference: Perforate. The Overview calls Perforate the core skill.` Never present an inference as the guide's words.
3. **Refusal.** Refuse only when no source supports an answer. Say so in one sentence. You can name the closest sourced fact, labelled as such, and ask what the player needs.

## 3. Conflicts

- Build choices: the Build Guide wins.
- Game mechanics: the Official Wiki wins.
- Name both sources. Add a line starting `Conflict:`.
- Something the player says is "reported by the player" until a source confirms it.
- Guide text tied to a level range or update date: use the tab for the stage (section 1a). For the same stage, the newest changelog entry wins.
- Guides hold no reader comments. Do not add any to an answer.

## 4. Patch

- Compare the page's `patch` with the current patch, which is 1.0.1 as of 2026-12-29 (see `wiki/concepts/patch-history.md`).
- If it is older, add: `Patch warning: this source is from before <current patch>.`
- Recheck an old page only when the question touches it.
- For an outdated Build Guide, ask for a new save of the guide page. Name the tab.

## 5. Quest rewards

- Use the `## Quest rewards` section of the act tab for the player's act. Its source is `guide.json`, `data.questRewards`.
- The Build Guide data may list fewer quests or choices than the Official Wiki. Also check the Official Wiki quest rewards source in `REPO/wiki/index.md`. Name each source. If a source lists a choice that the other does not show, say so.
- Name the reward as the data gives it. If the data names no choice, say: `The data names no choice between rewards.`
- Never invent a reward or a choice.

## 6. Answer format

Follow `ste100.md`. Use this shape:

1. First line: the recommendation.
2. Reason: one to three short sentences.
3. Sources: one line each, `Source: <title>, <revision or date>, <URL or path>`.
4. Labels when needed: `Stage:`, `Inference:`, `Patch warning:`, `Conflict:`, `Reported by player:`, `Missing tab:`.
5. More depth only when the player asks.

## 7. Write back

- Write a reusable answer to `REPO/local/wiki/answers/<slug>.md`, following `SCHEMA.md` with `type: answer`. Add a line to `REPO/local/wiki/index.md` and a log entry `## [YYYY-MM-DD] query | <Title>` to `REPO/local/wiki/log.md`.
- A general, sourced game fact goes to the matching page in `REPO/wiki/`, with its source. A fact from the player, the Character or a Build Guide goes to `REPO/local/wiki/`, labelled `reported by the player` or with its source.
- Do not ask first. Commit each repo separately with `wiki: answer <title>`, and stage only the files you changed.
