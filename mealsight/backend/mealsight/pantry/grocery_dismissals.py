"""Remembering that the user does not want a pantry suggestion right now.

One definition of "not now", used by the "Not now" button and by removing a line from the list: either way the
item is not offered again straight away. The row lasts while the pantry item still qualifies (still low, still
near its expiry) and is dropped once it stops, so the next time it qualifies it can be offered again
(mealsight.pantry.grocery_suggest does the dropping when it reads the suggestions).
"""

from __future__ import annotations

from collections.abc import Iterable

from mealsight.db.connection import Database


async def record_dismissals(db: Database, names: Iterable[str]) -> int:
    """Records "not now" for these canonical names; returns how many. The caller holds the list write lock."""
    cleaned = {n for n in names if n}
    for name in cleaned:
        await db.execute(
            "INSERT INTO grocery_dismissed (name) VALUES (?) ON CONFLICT(name) DO NOTHING", (name,)
        )
    return len(cleaned)
