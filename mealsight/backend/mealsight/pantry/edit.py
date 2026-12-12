"""edit_pantry_item / delete_items_by_id — editing and removing pantry rows by their id.

Why by id. remove_items addresses a row by NAME plus a quantity to take off, which is right for cooking
but wrong for fixing a pantry: a row with no quantity (vision often cannot tell) has nothing to subtract
and could not be removed at all, and a delta edit ("add 2 to whatever is there") is racy if the pantry
changed since the page loaded. These functions take the row id and set absolute values.

A rename goes through the same canonicalisation every other path uses (normalize_ingredient, then the
synonym table), because the pantry stores canonical names and the matcher, shelf-life table and category
rules all read them. So typing "pork" over "meat look like ham or pork" makes that row pork everywhere,
not just on screen.

Deterministic, no LLM calls.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.category import PANTRY_CATEGORIES, resolve_category
from mealsight.pantry.models import DeleteItemOutcome, DeleteItemsResult, EditItemResult
from mealsight.pantry.query import row_to_item
from mealsight.pantry.shelf_life import load_shelf_life_map, resolve_shelf_life
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.pantry.edit")

MAX_NAME_LENGTH = 80
MAX_UNIT_LENGTH = 24
EDITABLE_FIELDS = frozenset({"name", "quantity", "unit", "category"})


class PantryEditError(Exception):
    """A rejected edit. `code` is "not_found", "invalid" or "conflict"; `parameter` names the bad field."""

    def __init__(self, code: str, message: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.parameter = parameter


def _clean_changes(changes: Mapping[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(changes) - EDITABLE_FIELDS)
    if unknown:
        raise PantryEditError("invalid", f"Cannot edit {', '.join(unknown)}.", unknown[0])
    cleaned: dict[str, Any] = {}
    if "name" in changes:
        name = " ".join(str(changes["name"] or "").split())
        if not name:
            raise PantryEditError("invalid", "A name is required.", "name")
        if len(name) > MAX_NAME_LENGTH:
            raise PantryEditError("invalid", f"Keep the name under {MAX_NAME_LENGTH} characters.", "name")
        cleaned["name"] = name
    if "quantity" in changes:
        quantity = changes["quantity"]
        if quantity is not None:
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, int | float)
                or not math.isfinite(quantity)
            ):
                raise PantryEditError("invalid", "Quantity must be a number.", "quantity")
            if quantity <= 0:
                raise PantryEditError(
                    "invalid",
                    "Quantity must be more than 0 (leave it blank if you don't know); use Remove to delete "
                    "the item.",
                    "quantity",
                )
            quantity = float(quantity)
        cleaned["quantity"] = quantity
    if "unit" in changes:
        unit = " ".join(str(changes["unit"] or "").split())
        if len(unit) > MAX_UNIT_LENGTH:
            raise PantryEditError("invalid", f"Keep the unit under {MAX_UNIT_LENGTH} characters.", "unit")
        cleaned["unit"] = unit or None
    if "category" in changes:
        category = str(changes["category"] or "").strip().lower()
        if category not in PANTRY_CATEGORIES:
            raise PantryEditError(
                "invalid", f"Category must be one of {', '.join(PANTRY_CATEGORIES)}.", "category"
            )
        cleaned["category"] = category
    return cleaned


def _same_unit(a: str | None, b: str | None) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


async def edit_pantry_item(
    item_id: int,
    changes: Mapping[str, Any],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> EditItemResult:
    """Applies name / quantity / unit / category changes to one pantry row, setting absolute values.

    Only the keys present in `changes` are touched; quantity may be None ("I don't know"). On a rename the
    new name is canonicalised exactly as a photo's would be, the category is re-derived from it (unless the
    same edit sets one) and the shelf life is re-estimated; added_date stays, since it is the same item.

    Renaming to a name another row already holds MERGES the two: that is what update_pantry already does
    with two sightings of one ingredient, and two rows with one canonical name would break every lookup by
    name. The surviving row is the existing one. Quantities add when the units agree (or one side has no
    unit or no quantity); different units on two real quantities are a "conflict" and nothing changes. The
    merged row keeps the earlier added_date, because the older stock is the one that spoils first.
    """
    pantry_db = pantry_db or get_pantry_db()
    cleaned = _clean_changes(changes)
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())
    shelf_life_map = await load_shelf_life_map(pantry_db)

    row = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))
    if row is None:
        raise PantryEditError("not_found", f"No pantry item found with id {item_id}.")
    previous_name = str(row["name"])
    typed_name = cleaned.get("name")

    new_name = (
        resolve_canonical(normalize_ingredient(typed_name), synonym_map)
        if typed_name is not None
        else previous_name
    )
    if typed_name is not None and not new_name:
        raise PantryEditError("invalid", "That name does not contain an ingredient.", "name")
    renamed = new_name != previous_name

    quantity = cleaned["quantity"] if "quantity" in cleaned else row["quantity"]
    unit = cleaned["unit"] if "unit" in cleaned else row["unit"]
    if "category" in cleaned:
        category = cleaned["category"]
    elif renamed:
        category = resolve_category(new_name, shelf_life_map)
    else:
        category = row["category"]
    shelf_days = (
        resolve_shelf_life(new_name, category, shelf_life_map)
        if (renamed or category != row["category"])
        else row["estimated_shelf_days"]
    )

    other = (
        await pantry_db.fetch_one("SELECT * FROM pantry WHERE name = ? AND id != ?", (new_name, item_id))
        if renamed
        else None
    )
    if other is not None:
        if (
            quantity is not None
            and other["quantity"] is not None
            and not _same_unit(unit, other["unit"])
            and (unit or other["unit"])
        ):
            raise PantryEditError(
                "conflict",
                f"Your pantry already has {new_name} counted in {other['unit'] or 'no unit'}, and this "
                f"one is counted in {unit or 'no unit'}. Change the unit so they match, then rename.",
            )
        merged_quantity = (
            (quantity or 0.0) + (other["quantity"] or 0.0)
            if (quantity is not None or other["quantity"] is not None)
            else None
        )
        merged_unit = other["unit"] or unit
        earlier = min(
            parse_sqlite_timestamp(row["added_date"]), parse_sqlite_timestamp(other["added_date"])
        ).strftime("%Y-%m-%d %H:%M:%S")
        later_seen = max(
            parse_sqlite_timestamp(row["last_seen_date"]), parse_sqlite_timestamp(other["last_seen_date"])
        ).strftime("%Y-%m-%d %H:%M:%S")
        merged_category = cleaned.get("category", other["category"])
        merged_shelf = (
            resolve_shelf_life(new_name, merged_category, shelf_life_map)
            if merged_category != other["category"]
            else other["estimated_shelf_days"]
        )
        await pantry_db.execute(
            "UPDATE pantry SET quantity = ?, unit = ?, category = ?, estimated_shelf_days = ?, "
            "added_date = ?, last_seen_date = ? WHERE id = ?",
            (merged_quantity, merged_unit, merged_category, merged_shelf, earlier, later_seen, other["id"]),
        )
        await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (item_id,))
        survivor = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (other["id"],))
        assert survivor is not None
        logger.info("pantry_items_merged", kept_id=other["id"], removed_id=item_id, name=new_name)
        return EditItemResult(
            action="merged",
            previous_name=previous_name,
            typed_name=typed_name,
            name=new_name,
            merged_into_id=int(other["id"]),
            item=row_to_item(survivor),
        )

    unchanged = (
        new_name == previous_name
        and quantity == row["quantity"]
        and unit == row["unit"]
        and category == row["category"]
    )
    if not unchanged:
        await pantry_db.execute(
            "UPDATE pantry SET name = ?, quantity = ?, unit = ?, category = ?, estimated_shelf_days = ? "
            "WHERE id = ?",
            (new_name, quantity, unit, category, shelf_days, item_id),
        )
    updated = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))
    assert updated is not None
    return EditItemResult(
        action="unchanged" if unchanged else "updated",
        previous_name=previous_name,
        typed_name=typed_name,
        name=new_name,
        merged_into_id=None,
        item=row_to_item(updated),
    )


async def delete_items_by_id(item_ids: Sequence[int], pantry_db: Database | None = None) -> DeleteItemsResult:
    """Deletes each row by id, independently, and reports every row's outcome.

    A row with no quantity deletes like any other (that was the bug this replaces). Rows are deleted one at a
    time and one failing does not stop the rest, so a partial failure is possible and is reported per id:
    "deleted", "not_found" (already gone: another tab or a cook removed it first) or "failed" with the reason.
    Deleting a wrongly-identified item is a correction, not consumption, so nothing is written to
    consumption_log (remove_items, which cooking uses, does log).
    """
    pantry_db = pantry_db or get_pantry_db()
    outcomes: list[DeleteItemOutcome] = []
    for item_id in dict.fromkeys(item_ids):
        try:
            row = await pantry_db.fetch_one("SELECT id, name FROM pantry WHERE id = ?", (item_id,))
            if row is None:
                outcomes.append(DeleteItemOutcome(id=item_id, name=None, status="not_found"))
                continue
            await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (item_id,))
            outcomes.append(DeleteItemOutcome(id=item_id, name=str(row["name"]), status="deleted"))
        except Exception as exc:  # noqa: BLE001 - one bad row must not hide the others' results
            logger.error("pantry_delete_failed", item_id=item_id, exc_info=True)
            outcomes.append(
                DeleteItemOutcome(
                    id=item_id, name=None, status="failed", error=str(exc) or type(exc).__name__
                )
            )
    return DeleteItemsResult(
        outcomes=outcomes,
        deleted_count=sum(o.status == "deleted" for o in outcomes),
        not_found_count=sum(o.status == "not_found" for o in outcomes),
        failed_count=sum(o.status == "failed" for o in outcomes),
    )
