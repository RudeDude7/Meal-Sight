"""Containers of different sizes: the row says so, shows only what is left, and the flag clears by rule.

SET: a container of a different size is added to a tracked row.
CLEAR: the user states a size (an edit that carries one, or Replace), or the row stops being tracked or is
used up.
NOT CLEARED: cooking from it, editing what is left, or adding another container of the (average) size: none of
those say what the containers actually are, so the count stays unclaimed.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mealsight.db.connection import Database
from mealsight.db.init import _add_missing_columns
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import edit_pantry_item
from mealsight.pantry.models import RemovalItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.remove import remove_items


async def _bag(db: Database, size: float, *, containers: float = 1, mode: str = "add") -> None:
    result = await confirm_items(
        [
            ConfirmItem(
                name="flour",
                quantity=containers,
                unit="bag",
                category="grain",
                package_amount=size,
                package_amount_unit="g",
                mode=mode,  # type: ignore[arg-type]
            )
        ],
        pantry_db=db,
        synonym_map={},
    )
    assert result.failed_count == 0, result.outcomes


async def _item(db: Database):  # type: ignore[no-untyped-def]
    return next(i for i in await get_pantry(pantry_db=db) if i.name == "flour")


async def test_a_500_g_bag_beside_a_1_kg_one_is_flagged_and_claims_no_count(pantry_db: Database) -> None:
    await _bag(pantry_db, 500)
    assert not (await _item(pantry_db)).sizes_differ
    await _bag(pantry_db, 1000)

    item = await _item(pantry_db)
    assert item.sizes_differ and item.remaining_amount == 1500
    assert item.quantity_text is None  # no "2 bags": there are no two bags of one size


async def test_two_genuine_1_kg_bags_are_not_flagged_and_keep_their_count(pantry_db: Database) -> None:
    await _bag(pantry_db, 1000)
    await _bag(pantry_db, 1000)

    item = await _item(pantry_db)
    assert not item.sizes_differ
    assert (item.quantity, item.package_amount, item.quantity_text) == (2, 1000, "2 bags")


async def test_cooking_editing_what_is_left_and_adding_an_average_sized_bag_do_not_clear_it(
    pantry_db: Database,
) -> None:
    await _bag(pantry_db, 500)
    await _bag(pantry_db, 1000)
    await remove_items(
        [RemovalItemInput(name="flour", quantity_used=0, amount_used=100, amount_unit="g")],
        pantry_db=pantry_db,
    )
    assert (await _item(pantry_db)).sizes_differ
    row_id = (await _item(pantry_db)).id
    await edit_pantry_item(row_id, {"remaining_amount": 1200}, pantry_db=pantry_db)
    assert (await _item(pantry_db)).sizes_differ
    average = (await _item(pantry_db)).package_amount
    assert average is not None
    await _bag(pantry_db, average)  # a bag the size of the average is still not a known size
    assert (await _item(pantry_db)).sizes_differ


async def test_stating_a_size_clears_it(pantry_db: Database) -> None:
    await _bag(pantry_db, 500)
    await _bag(pantry_db, 1000)
    row_id = (await _item(pantry_db)).id

    await edit_pantry_item(row_id, {"package_amount": 750.0}, pantry_db=pantry_db)

    item = await _item(pantry_db)
    assert not item.sizes_differ and item.package_amount == 750 and item.remaining_amount == 1500


async def test_replace_clears_it_and_stopping_the_tracking_clears_it(pantry_db: Database) -> None:
    await _bag(pantry_db, 500)
    await _bag(pantry_db, 1000)
    await _bag(pantry_db, 1000, containers=2, mode="replace")
    item = await _item(pantry_db)
    assert not item.sizes_differ and item.quantity_text == "2 bags" and item.remaining_amount == 2000

    await pantry_db.execute("UPDATE pantry SET sizes_differ = 1 WHERE name = 'flour'")
    await edit_pantry_item(item.id, {"package_amount": None}, pantry_db=pantry_db)
    after = await pantry_db.fetch_one("SELECT sizes_differ, package_amount FROM pantry WHERE name = 'flour'")
    assert after is not None and after["package_amount"] is None and after["sizes_differ"] is None


async def test_a_database_made_before_the_column_gets_it_and_its_rows_read_as_not_differing(
    tmp_path: Path,
) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE pantry (id INTEGER PRIMARY KEY, name TEXT, quantity REAL)")
        conn.execute("INSERT INTO pantry (name, quantity) VALUES ('flour', 2)")
    db = Database(path, "pantry", tmp_path / "x.sql")
    try:
        await _add_missing_columns(db)
        row = await db.fetch_one("SELECT name, quantity, sizes_differ FROM pantry")
        assert row is not None and (row["name"], row["quantity"], row["sizes_differ"]) == ("flour", 2, None)
    finally:
        await db.close()
