"""Remembered corrections: what the user meant when vision hedged.

Vision sometimes writes a phrase like "meat likely pork". If the user renames that row to "ham", the
next photo that makes vision write the same phrase should say "ham" already. That is an alias, kept
in pantry.db in the `pantry_aliases` table, keyed by a signature of the phrase vision wrote.

What an alias is, and is not:
- It is a correction of THIS installation's vision output. It never reaches recipes.db, the synonym table or
  recipe matching (the recipe database is pinned reference data rebuilt on every deploy, and one person's
  correction of a blurry photo must not change what "pork" means for anyone's recipes).
- It is applied when a photo is read, so the proposal on the capture screen already shows the corrected
  name (and says it was corrected). It is NOT applied when rows merge: a merge also serves manual edits
  and explicit reverts, and applying it there would make an alias impossible to undo by renaming.
- Only hedged phrases that still say something ("meat likely pork") can be aliased. A phrase that says nothing
  ("meat unspecified type") is shared by every unknown piece of meat, so one correction would claim them all.
- The latest rename wins. Every change is kept in `pantry_alias_history`. Renaming a row back to what vision
  said removes the alias.

"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.utils.vision_uncertainty import analyse_vision_name, signature


class PantryAlias(BaseModel):
    model_config = ConfigDict(frozen=True)

    vision_key: str
    vision_text: str
    name: str
    updated_at: str


def alias_key(vision_text: str) -> str:
    """The lookup key for a phrase vision wrote: its content words in any order (see `signature`)."""
    return signature(vision_text)


def can_alias(vision_text: str) -> bool:
    """Only a hedged phrase that still says something can carry a correction."""
    analysis = analyse_vision_name(vision_text)
    return analysis.uncertain and not analysis.generic and bool(alias_key(vision_text))


async def load_alias_map(pantry_db: Database) -> dict[str, str]:
    rows = await pantry_db.fetch_all("SELECT vision_key, name FROM pantry_aliases")
    return {str(r["vision_key"]): str(r["name"]) for r in rows}


async def list_aliases(pantry_db: Database) -> list[PantryAlias]:
    rows = await pantry_db.fetch_all(
        "SELECT vision_key, vision_text, name, updated_at FROM pantry_aliases ORDER BY updated_at DESC"
    )
    return [
        PantryAlias(
            vision_key=str(r["vision_key"]),
            vision_text=str(r["vision_text"]),
            name=str(r["name"]),
            updated_at=str(r["updated_at"]),
        )
        for r in rows
    ]


async def forget_alias(pantry_db: Database, vision_key: str) -> bool:
    row = await pantry_db.fetch_one("SELECT name FROM pantry_aliases WHERE vision_key = ?", (vision_key,))
    if row is None:
        return False
    await pantry_db.execute("DELETE FROM pantry_aliases WHERE vision_key = ?", (vision_key,))
    await pantry_db.execute(
        "INSERT INTO pantry_alias_history (vision_key, name, action) VALUES (?, ?, 'forgotten')",
        (vision_key, row["name"]),
    )
    return True


CorrectionResult = Literal["set", "unchanged", "removed", "ignored"]


async def record_correction(
    pantry_db: Database, vision_text: str | None, new_name: str, synonyms: Mapping[str, str]
) -> CorrectionResult:
    """The user ended up calling a row `new_name` although vision wrote `vision_text`. Remember or forget.

    "ignored": nothing to remember (no vision text, or a phrase that cannot carry an alias).
    "removed": `new_name` is what vision itself would produce, so an existing alias is dropped (rename-back).
    "set" / "unchanged": the alias now maps the phrase to `new_name` (a second, different rename replaces the
    first and both stay in the history)."""
    if not vision_text or not can_alias(vision_text):
        return "ignored"
    key = alias_key(vision_text)
    target = resolve_canonical(normalize_ingredient(new_name), synonyms)
    if not target:
        return "ignored"
    existing = await pantry_db.fetch_one("SELECT name FROM pantry_aliases WHERE vision_key = ?", (key,))
    if target == resolve_canonical(normalize_ingredient(vision_text), synonyms):  # what vision itself says
        if existing is None:
            return "unchanged"
        await pantry_db.execute("DELETE FROM pantry_aliases WHERE vision_key = ?", (key,))
        await pantry_db.execute(
            "INSERT INTO pantry_alias_history (vision_key, name, action) VALUES (?, ?, 'reverted')",
            (key, target),
        )
        return "removed"
    if existing is not None and existing["name"] == target:
        return "unchanged"
    await pantry_db.execute(
        "INSERT INTO pantry_aliases (vision_key, vision_text, name) VALUES (?, ?, ?) "
        "ON CONFLICT(vision_key) DO UPDATE SET name = excluded.name, updated_at = CURRENT_TIMESTAMP",
        (key, vision_text, target),
    )
    await pantry_db.execute(
        "INSERT INTO pantry_alias_history (vision_key, name, action) VALUES (?, ?, 'set')", (key, target)
    )
    return "set"
