"""Packaged items with a real amount: drawing, adding, editing. Untracked rows behave as they always did.

Container rule under test: quantity = ceil(remaining_amount / package_amount)."""

from __future__ import annotations

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import PantryEditError, edit_pantry_item
from mealsight.pantry.models import PantryItemInput, RemovalItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.remove import remove_items
from mealsight.pantry.update import update_pantry


async def _row(db: Database, name: str) -> dict[str, object] | None:
    row = await db.fetch_one("SELECT * FROM pantry WHERE name = ?", (name,))
    return None if row is None else dict(row)


async def _jar(db: Database, *, containers: float = 1, size: float = 450, unit: str = "g") -> None:
    result = await confirm_items(
        [
            ConfirmItem(
                name="peanut butter",
                quantity=containers,
                unit="jar",
                category="other",
                package_amount=size,
                package_amount_unit=unit,
            )
        ],
        pantry_db=db,
        synonym_map={},
    )
    assert result.failed_count == 0, result.outcomes


def _draw(grams: float) -> list[RemovalItemInput]:
    return [RemovalItemInput(name="peanut butter", quantity_used=0, amount_used=grams, amount_unit="g")]


async def test_adding_with_an_amount_stores_total_and_remaining_and_leaves_quantity_meaning_containers(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db)

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["quantity"], row["unit"]) == (1.0, "jar")  # still "1 jar"
    assert (row["package_amount"], row["package_unit"], row["remaining_amount"]) == (450.0, "g", 450.0)


async def test_a_typed_amount_in_other_units_is_stored_as_grams(pantry_db: Database) -> None:
    await _jar(pantry_db, size=1, unit="lb")

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert row["package_amount"] == pytest.approx(453.59237)
    assert row["package_unit"] == "g"


async def test_an_item_with_no_amount_is_untouched_by_all_of_this(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="peanut butter", quantity=2, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["package_amount"], row["package_unit"], row["remaining_amount"]) == (None, None, None)
    result = await remove_items(
        [RemovalItemInput(name="peanut butter", quantity_used=1)], pantry_db=pantry_db, synonym_map={}
    )
    assert result.details[0].quantity_remaining == 1.0
    assert result.details[0].amount_unit is None


async def test_three_draws_from_one_jar_keep_it_at_one_jar_until_empty(pantry_db: Database) -> None:
    await _jar(pantry_db)
    remaining: list[float] = []
    for grams in (129.0, 129.0, 129.0):
        result = await remove_items(_draw(grams), pantry_db=pantry_db, synonym_map={})
        row = await _row(pantry_db, "peanut butter")
        assert row is not None
        remaining.append(float(row["remaining_amount"]))  # type: ignore[arg-type]
        assert row["quantity"] == 1.0
        assert result.details[0].deleted is False

    assert remaining == pytest.approx([321.0, 192.0, 63.0])


async def test_drawing_more_than_remains_clamps_reports_the_gap_and_empties_the_jar(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db)
    await remove_items(_draw(400.0), pantry_db=pantry_db, synonym_map={})  # 50 g left

    result = await remove_items(_draw(129.0), pantry_db=pantry_db, synonym_map={})

    detail = result.details[0]
    assert (detail.amount_requested, detail.amount_removed, detail.discrepancy) == (129.0, 50.0, 79.0)
    assert detail.deleted is True
    assert await _row(pantry_db, "peanut butter") is None  # used up, never negative


async def test_emptying_a_container_while_another_is_unopened_drops_the_count_by_one(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db, containers=2)  # 900 g, two jars

    await remove_items(_draw(300.0), pantry_db=pantry_db, synonym_map={})  # open jar down to 150
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["remaining_amount"], row["quantity"]) == (600.0, 2.0)  # still two jars in play

    result = await remove_items(
        _draw(200.0), pantry_db=pantry_db, synonym_map={}
    )  # 400 left: one jar's worth

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["remaining_amount"], row["quantity"]) == (400.0, 1.0)
    assert result.details[0].quantity_removed == 1.0  # one container went
    assert result.details[0].deleted is False  # the other jar is still here


async def test_a_draw_larger_than_one_container_takes_the_rest_from_the_next(pantry_db: Database) -> None:
    await _jar(pantry_db, containers=2)

    await remove_items(_draw(500.0), pantry_db=pantry_db, synonym_map={})

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["remaining_amount"], row["quantity"]) == (400.0, 1.0)


async def test_a_second_jar_adds_a_container_and_its_amount(pantry_db: Database) -> None:
    await _jar(pantry_db)
    await remove_items(_draw(250.0), pantry_db=pantry_db, synonym_map={})  # 200 g left of jar one

    await _jar(pantry_db)  # buy another

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["remaining_amount"], row["quantity"], row["package_amount"]) == (650.0, 2.0, 450.0)


async def test_a_second_jar_of_a_different_size_uses_the_average_size(pantry_db: Database) -> None:
    await _jar(pantry_db, size=450)
    await _jar(pantry_db, size=340)

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert row["remaining_amount"] == 790.0
    assert row["package_amount"] == pytest.approx(395.0)
    assert row["quantity"] == 2.0


async def test_adding_an_amount_to_a_row_that_has_none_is_refused_with_the_way_out(
    pantry_db: Database,
) -> None:
    await confirm_items(
        [ConfirmItem(name="peanut butter", quantity=1, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )

    result = await confirm_items(
        [
            ConfirmItem(
                name="peanut butter", quantity=1, unit="jar", package_amount=450, package_amount_unit="g"
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )

    assert result.outcomes[0].status == "failed"
    assert "Replace" in (result.outcomes[0].error or "")
    row = await _row(pantry_db, "peanut butter")
    assert row is not None and row["quantity"] == 1.0  # nothing half-written


async def test_adding_without_an_amount_to_a_tracked_row_is_refused(pantry_db: Database) -> None:
    await _jar(pantry_db)

    result = await confirm_items(
        [ConfirmItem(name="peanut butter", quantity=1, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )

    assert result.outcomes[0].status == "failed"
    assert "amount" in (result.outcomes[0].error or "")


async def test_an_amount_in_a_different_kind_of_unit_is_refused(pantry_db: Database) -> None:
    await _jar(pantry_db)  # grams

    result = await confirm_items(
        [
            ConfirmItem(
                name="peanut butter", quantity=1, unit="jar", package_amount=500, package_amount_unit="ml"
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )

    assert result.outcomes[0].status == "failed"


async def test_a_photo_sighting_cannot_change_a_tracked_amount(pantry_db: Database) -> None:
    await _jar(pantry_db)
    await remove_items(_draw(128.0), pantry_db=pantry_db, synonym_map={})

    await update_pantry(
        [PantryItemInput(name="peanut butter", quantity=3, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )

    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["quantity"], row["remaining_amount"]) == (1.0, 322.0)


async def test_changing_the_container_count_moves_the_remaining_amount(pantry_db: Database) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None

    await edit_pantry_item(int(row["id"]), {"quantity": 2}, pantry_db=pantry_db, synonym_map={})
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["quantity"], row["remaining_amount"]) == (2.0, 900.0)

    await edit_pantry_item(int(row["id"]), {"quantity": 1}, pantry_db=pantry_db, synonym_map={})
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert (row["quantity"], row["remaining_amount"]) == (1.0, 450.0)


async def test_an_existing_row_can_be_given_an_amount_by_editing(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="peanut butter", quantity=1, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "peanut butter")
    assert row is not None

    await edit_pantry_item(
        int(row["id"]),
        {"package_amount": 450, "package_unit": "g", "remaining_amount": 300},
        pantry_db=pantry_db,
        synonym_map={},
    )

    after = await _row(pantry_db, "peanut butter")
    assert after is not None
    assert (after["package_amount"], after["remaining_amount"], after["quantity"]) == (450.0, 300.0, 1.0)


async def test_an_amount_that_disagrees_with_the_container_count_is_refused(pantry_db: Database) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None

    with pytest.raises(PantryEditError) as too_much:
        await edit_pantry_item(int(row["id"]), {"remaining_amount": 500}, pantry_db=pantry_db, synonym_map={})
    assert too_much.value.parameter == "remaining_amount"
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and after["remaining_amount"] == 450.0


async def test_stopping_tracking_returns_the_row_to_a_plain_count(pantry_db: Database) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None

    await edit_pantry_item(int(row["id"]), {"package_amount": None}, pantry_db=pantry_db, synonym_map={})

    after = await _row(pantry_db, "peanut butter")
    assert after is not None
    assert (after["package_amount"], after["package_unit"], after["remaining_amount"]) == (None, None, None)
    assert after["quantity"] == 1.0


async def test_the_pantry_listing_carries_fullness_only_for_tracked_rows(pantry_db: Database) -> None:
    await _jar(pantry_db)
    await remove_items(_draw(128.0), pantry_db=pantry_db, synonym_map={})
    await confirm_items(
        [ConfirmItem(name="egg", quantity=6, category="other")], pantry_db=pantry_db, synonym_map={}
    )

    items = {item.name: item for item in await get_pantry(pantry_db=pantry_db)}

    assert items["peanut butter"].fullness == pytest.approx(322 / 450)
    assert items["peanut butter"].remaining_amount == 322.0
    assert items["egg"].fullness is None
    assert items["egg"].package_amount is None


async def test_old_databases_gain_the_columns_without_losing_rows(tmp_path: object) -> None:
    import sqlite3
    from pathlib import Path

    from mealsight.db.connection import SCHEMA_DIR
    from mealsight.db.init import init_database

    path = Path(str(tmp_path)) / "old.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE pantry (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, quantity REAL, "
        "unit TEXT, category TEXT NOT NULL, freshness_status TEXT DEFAULT 'fresh', "
        "estimated_shelf_days INTEGER, added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
        "last_seen_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, source TEXT DEFAULT 'photo')"
    )
    con.execute("INSERT INTO pantry (name, quantity, unit, category) VALUES ('egg', 9, NULL, 'protein')")
    con.commit()
    con.close()

    db = Database(path, name="pantry", schema_path=SCHEMA_DIR / "pantry.sql")
    await init_database(db, db.schema_path)
    row = await db.fetch_one("SELECT * FROM pantry WHERE name = 'egg'")
    await db.close()

    assert row is not None
    assert row["quantity"] == 9.0
    assert (row["package_amount"], row["package_unit"], row["remaining_amount"]) == (None, None, None)


# --- a size says what a container holds, not how much is left -------------------------------------------


async def _half_used(db: Database) -> int:
    """One 450 g jar with 191 g left."""
    await _jar(db)
    row = await _row(db, "peanut butter")
    assert row is not None
    await edit_pantry_item(int(row["id"]), {"remaining_amount": 191}, pantry_db=db, synonym_map={})
    return int(row["id"])


async def _state(db: Database) -> tuple[float, str | None, float]:
    row = await _row(db, "peanut butter")
    assert row is not None
    return row["package_amount"], row["package_unit"], row["remaining_amount"]


async def test_saying_the_same_size_again_does_not_refill_a_half_used_container(pantry_db: Database) -> None:
    """The reset this guards: a size saved from a stale list or receipt put 191 g left back at 450 g."""
    item_id = await _half_used(pantry_db)
    await edit_pantry_item(
        item_id, {"package_amount": 450, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    assert await _state(pantry_db) == (450.0, "g", 191.0)


async def test_a_different_size_changes_what_a_container_holds_and_not_what_is_left(
    pantry_db: Database,
) -> None:
    item_id = await _half_used(pantry_db)
    await edit_pantry_item(
        item_id, {"package_amount": 1000, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    assert await _state(pantry_db) == (1000.0, "g", 191.0)


async def test_a_size_too_small_for_what_is_left_is_refused_and_nothing_changes(pantry_db: Database) -> None:
    item_id = await _half_used(pantry_db)
    with pytest.raises(PantryEditError) as refused:
        await edit_pantry_item(
            item_id, {"package_amount": 100, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
        )
    assert refused.value.parameter == "remaining_amount"
    assert await _state(pantry_db) == (450.0, "g", 191.0)


async def test_changing_the_unit_of_a_tracked_row_needs_the_amount_left_in_the_new_unit(
    pantry_db: Database,
) -> None:
    item_id = await _half_used(pantry_db)
    with pytest.raises(PantryEditError) as refused:
        await edit_pantry_item(
            item_id, {"package_amount": 450, "package_unit": "ml"}, pantry_db=pantry_db, synonym_map={}
        )
    assert "tracked in g" in refused.value.message and refused.value.parameter == "remaining_amount"
    assert await _state(pantry_db) == (450.0, "g", 191.0)

    await edit_pantry_item(
        item_id,
        {"package_amount": 450, "package_unit": "ml", "remaining_amount": 200},
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert await _state(pantry_db) == (450.0, "ml", 200.0)


async def test_remaining_amount_still_sets_what_is_left(pantry_db: Database) -> None:
    item_id = await _half_used(pantry_db)
    await edit_pantry_item(
        item_id,
        {"package_amount": 450, "package_unit": "g", "remaining_amount": 400},
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert await _state(pantry_db) == (450.0, "g", 400.0)


async def test_a_row_with_no_size_still_starts_full_when_given_one(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="peanut butter", quantity=2, unit="jar", category="other")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    await edit_pantry_item(
        int(row["id"]), {"package_amount": 450, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    assert await _state(pantry_db) == (450.0, "g", 900.0)


async def test_replace_with_a_size_still_means_full_containers(pantry_db: Database) -> None:
    """Replace states what the row is now, so it is full; only a bare size leaves what is left alone."""
    await _half_used(pantry_db)
    result = await confirm_items(
        [
            ConfirmItem(
                name="peanut butter",
                quantity=1,
                unit="jar",
                category="other",
                mode="replace",
                package_amount=450,
                package_amount_unit="g",
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.failed_count == 0, result.outcomes
    assert await _state(pantry_db) == (450.0, "g", 450.0)
