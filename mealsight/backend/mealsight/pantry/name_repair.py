"""Recomputes pantry match keys that the normalizer no longer writes the same way.

Twice now the key function changed under rows already stored: the accent fold ("Crème fraîche" was stored as
"cr me fra che") and the modifier rules ("Ground ginger" was stored as "ginger"). The typed text survives in
display_name (or, for a photo row, the key itself is the name), so the key can be recomputed from it.

SAFETY NET, NOT A MIGRATION: it is cheap (one pass over a pantry of a hundred rows), it never guesses, and
it is idempotent. A recomputed key another row already holds is a collision between two real rows; choosing
which survives would be a guess about someone's data, so it is reported and left alone.
"""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.pantry.name_repair")


async def repair_pantry_keys(pantry_db: Database, synonyms: dict[str, str]) -> dict[str, list[str]]:
    """Returns {"repaired": [new keys], "collisions": [display names left alone]}."""
    rows = await pantry_db.fetch_all("SELECT id, name, display_name FROM pantry")
    held = {row["name"] for row in await pantry_db.fetch_all("SELECT name FROM pantry")}
    repaired: list[str] = []
    collisions: list[str] = []
    for row in rows:
        shown = row["display_name"] or row["name"]
        key = resolve_canonical(normalize_ingredient(shown), synonyms)
        if not key or key == row["name"]:
            continue
        if key in held:
            collisions.append(shown)
            continue
        await pantry_db.execute("UPDATE pantry SET name = ? WHERE id = ?", (key, row["id"]))
        held.discard(row["name"])
        held.add(key)
        repaired.append(key)
    if repaired or collisions:
        logger.info("pantry_keys_repaired", repaired=repaired, collisions=collisions)
    return {"repaired": repaired, "collisions": collisions}
