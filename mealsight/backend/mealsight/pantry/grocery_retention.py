"""How many superseded grocery lists are kept.

A list the user's confirmed plan replaces is marked 'replaced' and kept, not deleted, in case it is wanted
back. Nothing reads them, and each new plan adds one, so left alone the table only grows (655 rows after
four months). They are pruned when a new list is WRITTEN: a scheduled job would be one more thing to run on
a host that sleeps, and this needs no clock.

Only superseded lists are ever deleted: 'replaced' rows, and 'recommendation' rows (a recommendation's list
kept beside a confirmed plan's). 'active' is the list the Grocery page shows and is never touched.

A 'recommendation' row is made by every recommendation requested while a plan is active (five in a day and a
half on the real pantry), and nothing reads one by id: the Grocery page works from the active list, and a
kept recommendation's lines are copied onto it. So the count only needs to be a safety margin for something
still in flight or open in another tab, and it is the same number as for replaced lists, held in its own
constant so the two can differ.
"""

from __future__ import annotations

from mealsight.db.connection import Database

KEEP_REPLACED_LISTS = 10
KEEP_RECOMMENDATION_LISTS = 10


async def prune_replaced_lists(db: Database, keep: int = KEEP_REPLACED_LISTS) -> int:
    """Keeps the `keep` newest 'replaced' lists and deletes the rest; returns how many were deleted."""
    before = await db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists WHERE status = 'replaced'")
    await db.execute(
        "DELETE FROM grocery_lists WHERE status = 'replaced' AND id NOT IN "
        "(SELECT id FROM grocery_lists WHERE status = 'replaced' ORDER BY id DESC LIMIT ?)",
        (keep,),
    )
    after = await db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists WHERE status = 'replaced'")
    return int(before["n"]) - int(after["n"]) if before and after else 0


async def prune_recommendation_lists(db: Database, keep: int = KEEP_RECOMMENDATION_LISTS) -> int:
    """Keeps the `keep` newest 'recommendation' lists and deletes the rest; returns how many were deleted."""
    before = await db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists WHERE status = 'recommendation'")
    await db.execute(
        "DELETE FROM grocery_lists WHERE status = 'recommendation' AND id NOT IN "
        "(SELECT id FROM grocery_lists WHERE status = 'recommendation' ORDER BY id DESC LIMIT ?)",
        (keep,),
    )
    after = await db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists WHERE status = 'recommendation'")
    return int(before["n"]) - int(after["n"]) if before and after else 0


async def prune_superseded_lists(db: Database) -> int:
    """Both prunes, run whenever a list is written: replaced and recommendation lists. Returns the total."""
    return await prune_replaced_lists(db) + await prune_recommendation_lists(db)
