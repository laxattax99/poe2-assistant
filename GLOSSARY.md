# PoE2 Assistant

A personal assistant that answers Path of Exile 2 questions from a maintained markdown wiki and knowledge of the player's own character.

## Language

**Official Wiki**:
The community-run Path of Exile 2 wiki at poe2wiki.net.
_Avoid_: the wiki (unqualified)

**Wiki Mirror**:
The local, read-only copy of the **Official Wiki**.
_Avoid_: scrape, dump

**Knowledge Wiki**:
The agent-written, interlinked pages compiled from sources and conversations.
_Avoid_: the wiki (unqualified), notes

**Local folder**:
The gitignored `local/` folder: its own git repository with no remote. It holds everything personal or guide-derived.
_Avoid_: private folder, personal wiki

**Build Guide**:
A published guide from a build site that the player has checked and confirmed for saving.
_Avoid_: build

**Character**:
The player's own in-game character: level, act, gear, gems, and the **Build Guide** it follows. Exactly one is active at a time.
_Avoid_: build, profile

**Market Checklist**:
The item category, filters, and minimum values to enter in the trade site search, with the order in which to relax them.
_Avoid_: search, filter list

**Dashboard**:
The optional web page for the active **Character**. It shows leveling, saved trade searches, and prices with a budget. It opens only when the player asks.
_Avoid_: web UI, app, panel

**Stage**:
One step of the leveling path in a **Build Guide**, such as Act 2 or Lvl 80. The **Character**'s level sets the current stage.
_Avoid_: tab, level range

**Stage Gem List**:
The skill gems and their supports that a **Build Guide** calls for at each **Stage**.
_Avoid_: gem list, gem plan

**Saved Search**:
A trade search that the assistant built, kept with its name, date and short filter summary.
_Avoid_: trade history, search link

**Price Watchlist**:
The items the player wants priced, kept for the **Character**.
_Avoid_: price list, watch list

**Currency on hand**:
The divine, exalted and chaos that the **Character** holds. Budget advice uses it.
_Avoid_: wallet, stash, funds
