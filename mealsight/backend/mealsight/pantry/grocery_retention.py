"""How many superseded grocery lists are kept.

A list the user's confirmed plan replaces is marked 'replaced' and kept, not deleted, in case it is wanted
back. Nothing reads them, and each new plan adds one, so left alone the table only grows (655 rows after four
months). They are pruned when a new list is WRITTEN: a scheduled job would be one more thing to run on a host
that sleeps, and this needs no clock.

Only 'replaced' rows are ever deleted. 'active' is the list the Grocery page shows and 'recommendation' is a
recommendation's list kept beside a confirmed plan's: both are serving a purpose.
"""

from __future__ import annotations

from mealsight.db.connection import Database

KEEP_REPLACED_LISTS = 10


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
