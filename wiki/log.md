# Knowledge Wiki log

Append-only. Each entry starts `## [YYYY-MM-DD] ingest|query|lint|refresh | Title`.

## [2026-12-29] refresh | Wiki Mirror test, limit 200

- Ran `mirror.py refresh --limit 200`: 200 titles, 200 written, 0 deleted. Partial run, not a full copy; the full mirror is fetched after landing.
- Live `page` renders: Uncut Skill Gem, Uncut Support Gem, Uncut gem, Trading, Trade (redirect), Version 1.0.0c, Version 1.0.1, Version history.

## [2026-12-29] ingest | Official Wiki uncut gems and trading

- Sources: Uncut Skill Gem (rev 56399), Uncut Support Gem (61037), Uncut gem (131169), Trading (55241), Version history (135708), Version 1.0.1 (158708).
- Patch warning: uncut and Trading sources predate 1.0.0. Current patch is 1.0.1.
- Created: sources (uncut gems, trading, version history); entities (Uncut Skill Gem, Uncut Support Gem, Official Wiki); concepts (Uncut gems, Trading, Patch history).
- Conflicts: none between official pages.

## [2026-12-29] ingest | Official Wiki List of quest rewards

- Source: List of quest rewards, revision 136864 (2026-12-09). Created: source page with the Act 3 reward table.
- Patch warning: the page was last revised before 1.0.1.
