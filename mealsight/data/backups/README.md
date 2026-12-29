# data/backups: which backup to trust

Written 29 Dec 2026. Nothing here was deleted. **Read this before restoring any backup.**

## Why this note exists

The databases run in SQLite WAL mode: recent writes sit in a `-wal` file until they are checkpointed into the `.db` file.
**Copying only the `.db` file silently leaves those writes out**, and the copy still opens, passes `integrity_check` and
shows rows, so a stale backup looks healthy. (Proof: a scratch database with 3 rows living only in its `-wal` was copied
with `shutil.copy2`; the copy held 0 rows and the old MD5 check said "match".)

`scripts/reset_demo_pantry.py` made the 21 `pantry.pre_reset_*` backups that way (`shutil.copy2` plus an MD5 of the
main file). **It was fixed on 29 Dec 2026**: it now backs up with SQLite's backup API and checks every table's rows
against the original before it goes on. Backups made after the fix are trustworthy; the ones below were not made safely and
**cannot be remade** (each source was reset straight afterwards).

## How a pantry.pre_reset_* backup is judged

The copy keeps the source file's modification time, which is when the source was last checkpointed. The name carries the
time the copy was made. **The gap between them is how long the source could have held writes only in its `-wal`.**
A gap of seconds is consistent with a clean shutdown (a checkpoint right before the copy) and no sign of missing rows; it
cannot be proven now. A longer gap means writes from that window may be missing.

## pantry.pre_reset_* (21; made by reset_demo_pantry.py before 29 Dec 2026, WAL-unsafe)

| File | Pantry rows in it | Gap (copy time minus source's last checkpoint) | Verdict |
|---|---|---|---|
| pantry.pre_reset_20261105.db | 218 | not recorded in the name | UNKNOWN |
| pantry.pre_reset_20261105_180701.db | 66 | 33 min | SUSPECT |
| pantry.pre_reset_20261105_180913.db | 64 | 2 min | SUSPECT |
| pantry.pre_reset_20261105_180920.db | 64 | 6s | SOUND |
| pantry.pre_reset_20261105_181043.db | 71 | 26s | SOUND |
| pantry.pre_reset_20261105_193700.db | 64 | 9s | SOUND |
| pantry.pre_reset_20261105_193739.db | 72 | 13s | SOUND |
| pantry.pre_reset_20261105_193829.db | 74 | 0s | SOUND |
| pantry.pre_reset_20261105_195501.db | 64 | 3 min | SUSPECT |
| pantry.pre_reset_20261105_195543.db | 64 | 41s | SOUND |
| pantry.pre_reset_20261106_160931.db | 64 | 2h06m | MOST SUSPECT |
| pantry.pre_reset_20261107_011412.db | 64 | 2 min | SUSPECT |
| pantry.pre_reset_20261211_184145.db | 89 | 10 min | SUSPECT |
| pantry.pre_reset_20261211_191400.db | 64 | 14 min | SUSPECT |
| pantry.pre_reset_20261211_194745.db | 90 | 19 min | SUSPECT |
| pantry.pre_reset_20261211_224014.db | 90 | 13 min | SUSPECT |
| pantry.pre_reset_20261212_113204.db | 82 | 3 min | SUSPECT |
| pantry.pre_reset_20261216_153629.db | 34 | 12s | SOUND |
| pantry.pre_reset_20261216_153706.db | 90 | 36s | SOUND |
| pantry.pre_reset_20261227_180711.db | 48 | 20s | SOUND |
| pantry.pre_reset_20261228_102455.db | 90 | 9h41m | MOST SUSPECT |

**9 sound-looking, 9 suspect, 2 most suspect, 1 unknown.** For a restore, prefer a SOUND one;
treat SUSPECT as possibly missing the last minutes before it; treat MOST SUSPECT as possibly missing hours. All of them are
demo-pantry states from before a reset, so the stakes are low, but a restore from a suspect one can quietly lose rows.

## Made correctly (SQLite backup API, checked against the live data when taken)

| File | Verdict |
|---|---|
| pantry.pre_sizes_differ_20261229.db | GOOD. Taken 28 Dec 23:44 before the `sizes_differ` migration; all 95 rows matched the live pantry afterwards. |
| pantry.pre_one_active_index_20261229.db | GOOD. Taken 29 Dec with the backup API before the one-active-grocery-list unique index was added to the real pantry; every table was identical to the live pantry when taken, integrity ok. (Nothing was deleted or retired by that change: the real pantry had 1 active, 5 recommendation and 10 replaced lists.) |
| recipes.pre_parse_fix_20261228.db | GOOD. Differs from the live recipes by exactly the 19 reparsed lines in 12 recipes (quantity, unit, stated_amount, stated_unit). It holds the earlier retag/reparse work too. |
| recipes.pre_retag_reparse_20261227.db | GOOD. Holds content the live `.db` file alone lacks (so it was WAL-aware); differs from the live recipes only by what was done after it (154 recipes: ingredients, dietary_tags). |

## Sidecar files (leave them)

`pantry.pre_sizes_differ_20261229.db-wal` / `-shm` and `recipes.pre_retag_reparse_20261227.db-wal` / `-shm` are SQLite's own
leftovers from opening those backups (the `-wal` files are 0 bytes). They are harmless; deleting them is unnecessary.

## Restoring safely

1. Stop the backend and every MCP server first (`scripts/reset_demo_pantry.py` refuses to run while they are alive).
2. Check the backup before using it: `sqlite3 <file> "PRAGMA integrity_check; SELECT COUNT(*) FROM pantry;"`.
3. Restore through SQLite, not `cp`: `sqlite3 <backup> ".backup '<target>'"`, and delete any stale `<target>-wal` / `-shm` first.
4. Back up the file you are about to replace, with `sqlite3 <live> ".backup '<new backup>'"`, never with `cp`.
