"""Recomputes pantry match keys that an older normalizer damaged.

Before the accent fold, "Crème fraîche" was stored under the key "cr me fra che" (each accented letter
became a space); a possessive left a stray "s"; "looks" lost its "s". The typed text survived in
display_name, so a key can be recomputed from it.

SAFETY NET, NOT A MIGRATION: the real pantry holds no such row (checked when this was written; its only
damaged keys are two evaluation-fixture rows that carry no typed text). It exists so a database that does
hold some is corrected on its next start, and it is deliberately cheap: it only looks at rows whose typed
text has a character the old normalizer mangled, and it never guesses. A recomputed key that another row
already holds is a collision between two real rows; choosing which survives would be a guess about
someone's data, so it is reported and left alone. Idempotent.
"""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.pantry.name_repair")

_MANGLED_BY_OLD_KEY = ("'", "’", "&")


def _could_have_been_mangled(text: str) -> bool:
    return any(ord(ch) > 127 for ch in text) or any(ch in text for ch in _MANGLED_BY_OLD_KEY)


async def repair_pantry_keys(pantry_db: Database, synonyms: dict[str, str]) -> dict[str, list[str]]:
    """Returns {"repaired": [new keys], "collisions": [display names left alone]}."""
    rows = await pantry_db.fetch_all(
        "SELECT id, name, display_name FROM pantry WHERE display_name IS NOT NULL"
    )
    held = {row["name"] for row in await pantry_db.fetch_all("SELECT name FROM pantry")}
    repaired: list[str] = []
    collisions: list[str] = []
    for row in rows:
        shown = row["display_name"]
        if not _could_have_been_mangled(shown):
            continue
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
