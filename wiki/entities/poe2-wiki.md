---
title: "Official Wiki (poe2wiki.net)"
type: entity
sources:
  - "https://www.poe2wiki.net/wiki/Path_of_Exile_2_Wiki"
patch: "unknown"
updated: 2026-12-29
confidence: high
status: current
---

The Official Wiki is the community-run Path of Exile 2 wiki at poe2wiki.net. Its content is licensed CC BY-NC-SA 3.0.

## How this project uses it

- The Wiki Mirror is a local, read-only copy, built by `scripts/mirror.py` through the MediaWiki API. It is gitignored.
- The mirror sends an honest User-Agent, one request at a time, with a pause between requests.
- Every page the agent cites gives its revision id and revision date.
- The official wiki wins on game mechanics. See the rule in `SCHEMA.md`.

## Pages that use this entity

- [Uncut gems](../concepts/uncut-gems.md)
- [Trading](../concepts/trading.md)
- [Patch history](../concepts/patch-history.md)
