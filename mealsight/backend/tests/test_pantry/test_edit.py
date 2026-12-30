"""edit_pantry_item and delete_items_by_id: editing and removing rows by id, and what a rename does."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.pantry.edit import PantryEditError, delete_items_by_id, edit_pantry_item
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.update import update_pantry

# normalize_ingredient strips "ham or pork"-style noise only as far as its rules go; the synonym table is
# what maps a spelling to its canonical name, so the tests pass a small hand-built one.
SYNONYMS = {"pork loin": "pork", "scallion": "green onion"}


async def _add(db: Database, name: str, quantity: float | None, unit: str | None, category: str) -> int:
    await update_pantry(
        [PantryItemInput(name=name, quantity=quantity, unit=unit, category=category)],
        pantry_db=db,
        synonym_map=SYNONYMS,
    )
    canonical = resolve_canonical(normalize_ingredient(name), SYNONYMS)
    row = await db.fetch_one("SELECT id FROM pantry WHERE name = ?", (canonical,))
    assert row is not None
    return int(row["id"])


async def _row(db: Database, item_id: int) -> Any:
    return await db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))


# --- delete -------------------------------------------------------------------------------------------


async def test_a_row_with_no_quantity_deletes_like_any_other(pantry_db: Database) -> None:
    """The bug: remove_items needs a number to subtract, so a quantity-less row could never be removed."""
    item_id = await _add(pantry_db, "blueberry", None, "count", "fruit")
    result = await delete_items_by_id([item_id], pantry_db=pantry_db)
    assert [o.status for o in result.outcomes] == ["deleted"]
    assert await _row(pantry_db, item_id) is None


async def test_deleting_a_correction_is_not_consumption(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "granola", 1.0, "pack", "grain")
    await delete_items_by_id([item_id], pantry_db=pantry_db)
    assert await pantry_db.fetch_all("SELECT * FROM consumption_log") == []


async def test_a_bulk_delete_reports_each_row_and_one_failure_does_not_stop_the_rest(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = [await _add(pantry_db, n, 1.0, "count", "fruit") for n in ("apple", "banana", "lime", "plum")]
    real_execute = pantry_db.execute

    async def flaky(sql: str, params: Any = ()) -> Any:
        if sql.startswith("DELETE FROM pantry") and params == (ids[1],):
            raise RuntimeError("database is locked")
        return await real_execute(sql, params)

    monkeypatch.setattr(pantry_db, "execute", flaky)
    result = await delete_items_by_id([ids[0], ids[1], 9999, ids[2]], pantry_db=pantry_db)

    by_id = {o.id: o for o in result.outcomes}
    assert by_id[ids[0]].status == "deleted" and by_id[ids[2]].status == "deleted"
    assert (
        by_id[ids[1]].status == "failed" and by_id[ids[1]].error == "That item could not be deleted."
    )  # no database text
    assert by_id[9999].status == "not_found"
    assert (result.deleted_count, result.failed_count, result.not_found_count) == (2, 1, 1)
    remaining = {i.name for i in await get_pantry(pantry_db=pantry_db)}
    assert remaining == {"banana", "plum"}, "the failed row and the untouched row are still there"


async def test_duplicate_ids_in_one_request_are_deleted_once(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "apple", 1.0, "count", "fruit")
    result = await delete_items_by_id([item_id, item_id], pantry_db=pantry_db)
    assert [o.status for o in result.outcomes] == ["deleted"]


# --- edit: absolute values ---------------------------------------------------------------------------------


async def test_quantity_is_set_not_added(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "rice", 5.0, "cup", "grain")
    result = await edit_pantry_item(item_id, {"quantity": 2}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert result.action == "updated" and result.item.quantity == 2.0
    # Setting it again to the same value is idempotent, which a delta never is.
    again = await edit_pantry_item(item_id, {"quantity": 2}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert again.action == "unchanged" and again.item.quantity == 2.0


async def test_a_stale_page_cannot_corrupt_the_quantity(pantry_db: Database) -> None:
    """The delta path sent 'new - what the page last saw'; if the pantry changed since, it landed wrong."""
    item_id = await _add(pantry_db, "rice", 5.0, "cup", "grain")
    await update_pantry(  # someone else (a photo) adds 3 after the page loaded
        [PantryItemInput(name="rice", quantity=3.0, unit="cup", category="grain")],
        pantry_db=pantry_db,
        synonym_map=SYNONYMS,
    )
    await edit_pantry_item(item_id, {"quantity": 4}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert (await _row(pantry_db, item_id))["quantity"] == 4.0, "the user asked for 4, so it is 4"


async def test_quantity_can_be_cleared_to_unknown_and_unit_and_category_set(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "rice", 5.0, "cup", "grain")
    result = await edit_pantry_item(
        item_id,
        {"quantity": None, "unit": "  bag ", "category": "other"},
        pantry_db=pantry_db,
        synonym_map=SYNONYMS,
    )
    assert (result.item.quantity, result.item.unit, result.item.category) == (None, "bag", "other")


@pytest.mark.parametrize(
    ("changes", "parameter"),
    [
        ({"quantity": 0}, "quantity"),
        ({"quantity": -1}, "quantity"),
        ({"quantity": "lots"}, "quantity"),
        ({"quantity": float("nan")}, "quantity"),
        ({"name": "   "}, "name"),
        ({"name": "x" * 200}, "name"),
        ({"category": "snacks"}, "category"),
        ({"source": "photo"}, "source"),
    ],
)
async def test_invalid_edits_are_rejected_naming_the_field(
    pantry_db: Database, changes: dict[str, Any], parameter: str
) -> None:
    item_id = await _add(pantry_db, "rice", 5.0, "cup", "grain")
    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(item_id, changes, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert caught.value.code == "invalid" and caught.value.parameter == parameter
    assert (await _row(pantry_db, item_id))["quantity"] == 5.0, "a rejected edit changes nothing"


async def test_editing_a_row_that_is_gone_is_not_found(pantry_db: Database) -> None:
    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(404, {"quantity": 1}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert caught.value.code == "not_found"


# --- edit: rename -------------------------------------------------------------------------------------------


async def test_a_rename_is_canonicalised_like_a_photo_name_and_rederives_category_and_shelf_life(
    pantry_db: Database,
) -> None:
    item_id = await _add(pantry_db, "meat look like ham or pork", 1.0, "pack", "other")
    before = await _row(pantry_db, item_id)
    result = await edit_pantry_item(item_id, {"name": "Pork Loin"}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    after = await _row(pantry_db, item_id)
    assert result.typed_name == "Pork Loin" and result.name == "pork", "stored canonical, not as typed"
    assert result.previous_name == before["name"] and after["name"] == "pork"
    assert after["category"] == "protein", "re-derived from the new name"
    assert after["estimated_shelf_days"] == 2, "protein's shelf life, not the garbled name's"
    assert after["added_date"] == before["added_date"], "same physical item: its age is unchanged"


async def test_an_explicit_category_in_the_same_edit_wins_over_the_derived_one(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "mystery meat", 1.0, "pack", "other")
    result = await edit_pantry_item(
        item_id, {"name": "pork", "category": "other"}, pantry_db=pantry_db, synonym_map=SYNONYMS
    )
    assert result.item.category == "other"


async def test_renaming_to_an_existing_item_merges_the_rows(pantry_db: Database) -> None:
    garbled = await _add(pantry_db, "meat look like ham or pork", 2.0, "pack", "other")
    pork = await _add(pantry_db, "pork", 1.0, "pack", "protein")
    await pantry_db.execute("UPDATE pantry SET added_date = '2026-01-01 00:00:00' WHERE id = ?", (garbled,))
    result = await edit_pantry_item(garbled, {"name": "pork"}, pantry_db=pantry_db, synonym_map=SYNONYMS)

    assert result.action == "merged" and result.merged_into_id == pork
    assert await _row(pantry_db, garbled) is None
    survivor = await _row(pantry_db, pork)
    assert survivor["quantity"] == 3.0 and survivor["category"] == "protein"
    assert survivor["added_date"].startswith("2026-01-01"), (
        "the older stock spoils first, so its date is kept"
    )
    assert [i.name for i in await get_pantry(search="pork", pantry_db=pantry_db)] == ["pork"], "one row"


async def test_a_merge_with_no_quantity_on_one_side_keeps_the_known_amount(pantry_db: Database) -> None:
    unknown = await _add(pantry_db, "meat unspecified", None, None, "other")
    pork = await _add(pantry_db, "pork", 2.0, "pack", "protein")
    result = await edit_pantry_item(unknown, {"name": "pork"}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert result.action == "merged" and result.item.quantity == 2.0 and result.item.unit == "pack"
    assert result.item.id == pork


async def test_a_merge_of_two_quantities_in_different_units_is_refused_and_changes_nothing(
    pantry_db: Database,
) -> None:
    garbled = await _add(pantry_db, "meat look like pork", 2.0, "pack", "other")
    pork = await _add(pantry_db, "pork", 500.0, "g", "protein")
    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(garbled, {"name": "pork"}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert caught.value.code == "conflict" and "unit" in caught.value.message
    assert (await _row(pantry_db, garbled)) is not None
    assert (await _row(pantry_db, pork))["quantity"] == 500.0


async def test_a_rename_that_changes_nothing_is_unchanged(pantry_db: Database) -> None:
    item_id = await _add(pantry_db, "pork", 1.0, "pack", "protein")
    result = await edit_pantry_item(item_id, {"name": "pork"}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert result.action == "unchanged" and result.name == "pork" and result.item.display_name is None


async def test_retyping_a_name_in_other_capitals_changes_only_how_it_is_shown(pantry_db: Database) -> None:
    # The match key is the same ("pork"); the typed name is what the user sees, so it is kept as typed.
    item_id = await _add(pantry_db, "pork", 1.0, "pack", "protein")
    result = await edit_pantry_item(item_id, {"name": "PORK"}, pantry_db=pantry_db, synonym_map=SYNONYMS)
    assert result.action == "updated" and result.name == "pork" and result.item.display_name == "PORK"


def test_the_frontend_category_list_matches_the_backends() -> None:
    """The edit form offers exactly the categories the endpoint accepts: a mismatch would let a user pick a
    category the server then rejects, or hide one a row already has."""
    import re
    from pathlib import Path

    from mealsight.pantry.category import PANTRY_CATEGORIES, resolve_category

    source = (
        Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "pantryCategories.ts"
    ).read_text()
    listed = re.findall(r"'([a-z]+)'", source.split("export const PANTRY_CATEGORIES = [")[1].split("]")[0])
    assert tuple(listed) == PANTRY_CATEGORIES
    # and every category the rules can produce is one a user may pick
    for name in ("pork", "cumin", "water", "milk", "rice", "ketchup", "apple", "carrot"):
        assert resolve_category(name, {}) in PANTRY_CATEGORIES


# ---- the amount fields disagreeing: said in the user's terms ----------------------------------------------


async def _chicken(pantry_db: Database) -> int:
    await pantry_db.execute(
        "INSERT INTO pantry (name, quantity, unit, category) VALUES ('chicken', 2, 'pieces', 'protein')"
    )
    row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'chicken'")
    assert row is not None
    return int(row["id"])


async def test_a_left_amount_that_does_not_fit_the_containers_says_what_was_entered_and_what_it_implies(
    pantry_db: Database,
) -> None:
    item_id = await _chicken(pantry_db)

    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(
            item_id,
            {"package_amount": 250.0, "package_unit": "g", "remaining_amount": 1.0},
            pantry_db=pantry_db,
            synonym_map={},
        )

    message = caught.value.message
    assert caught.value.parameter == "remaining_amount"
    assert message == (
        "2 containers of 250 g hold 500 g in all, so 1 g left in total is only 1 container's worth, not 2. "
        "Change the number of containers to 1, or enter what is left across all 2 together."
    )
    assert message.count(". ") + 1 <= 2  # what was entered and what it implies, then ONE next step
    assert "fits in" not in message and "agree" not in message  # not the constraint's phrasing


async def test_more_left_than_the_containers_hold_says_left_is_the_total(pantry_db: Database) -> None:
    item_id = await _chicken(pantry_db)

    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(
            item_id,
            {"package_amount": 250.0, "package_unit": "g", "remaining_amount": 900.0},
            pantry_db=pantry_db,
            synonym_map={},
        )

    assert caught.value.message == (
        "2 containers of 250 g hold 500 g in all, but you entered 900 g left. "
        "Enter what is left across all of them, 500 g or less."
    )


async def test_giving_the_count_and_the_size_alone_defaults_what_is_left_to_the_total(
    pantry_db: Database,
) -> None:
    item_id = await _chicken(pantry_db)

    await edit_pantry_item(
        item_id, {"package_amount": 250.0, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )

    row = await pantry_db.fetch_one(
        "SELECT quantity, package_amount, remaining_amount FROM pantry WHERE id = ?", (item_id,)
    )
    assert row is not None and (row["quantity"], row["package_amount"], row["remaining_amount"]) == (
        2.0,
        250.0,
        500.0,
    )
