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


# --- a tracked row cannot contradict itself ---------------------------------------------------------------


async def test_a_tracked_row_cannot_hold_a_fraction_of_a_container(pantry_db: Database) -> None:
    await _jar(pantry_db, containers=2)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    for changes in ({"quantity": 0.5}, {"quantity": 1.5}, {"quantity": 0.5, "remaining_amount": 200}):
        with pytest.raises(PantryEditError) as refused:
            await edit_pantry_item(int(row["id"]), changes, pantry_db=pantry_db, synonym_map={})
        assert refused.value.parameter in ("quantity", "remaining_amount"), changes
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and (after["quantity"], after["remaining_amount"]) == (2.0, 900.0)
    with pytest.raises(PantryEditError) as bare:
        await edit_pantry_item(int(row["id"]), {"quantity": 0.5}, pantry_db=pantry_db, synonym_map={})
    assert bare.value.parameter == "quantity"
    assert "whole containers" in bare.value.message and "amount left" in bare.value.message


async def test_a_tracked_row_cannot_have_its_unit_changed_to_a_measure(pantry_db: Database) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    for unit in ("g", "kg", "ml", "cup", "oz"):
        with pytest.raises(PantryEditError) as refused:
            await edit_pantry_item(int(row["id"]), {"unit": unit}, pantry_db=pantry_db, synonym_map={})
        assert refused.value.parameter == "unit" and "names the container" in refused.value.message
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and after["unit"] == "jar"
    await edit_pantry_item(
        int(row["id"]), {"unit": "tub"}, pantry_db=pantry_db, synonym_map={}
    )  # a container word
    assert (await _row(pantry_db, "peanut butter"))["unit"] == "tub"  # type: ignore[index]


async def test_the_unit_may_become_a_measure_in_the_same_edit_that_stops_tracking(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    await edit_pantry_item(
        int(row["id"]),
        {"package_amount": None, "unit": "g", "quantity": 450},
        pantry_db=pantry_db,
        synonym_map={},
    )
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and (after["unit"], after["quantity"], after["package_amount"]) == (
        "g",
        450.0,
        None,
    )


async def test_an_untracked_row_may_still_hold_a_fraction_in_any_unit(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="rice", quantity=2, unit="bag", category="grain")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "rice")
    assert row is not None
    await edit_pantry_item(
        int(row["id"]), {"quantity": 0.5, "unit": "kg"}, pantry_db=pantry_db, synonym_map={}
    )
    after = await _row(pantry_db, "rice")
    assert after is not None and (after["quantity"], after["unit"]) == (0.5, "kg")


async def test_a_size_below_a_tenth_of_a_gram_is_refused_and_a_tenth_is_accepted(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="saffron", quantity=1, unit="jar", category="spice")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "saffron")
    assert row is not None
    for bad in (0.0001, 0.05, 0.099):
        with pytest.raises(PantryEditError) as refused:
            await edit_pantry_item(
                int(row["id"]),
                {"package_amount": bad, "package_unit": "g"},
                pantry_db=pantry_db,
                synonym_map={},
            )
        assert refused.value.parameter == "package_amount" and "at least 0.1" in refused.value.message
    for fine in (0.1, 0.5):
        await edit_pantry_item(
            int(row["id"]), {"package_amount": fine, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
        )
        assert (await _row(pantry_db, "saffron"))["package_amount"] == fine  # type: ignore[index]


async def test_the_floor_applies_to_a_new_item_with_a_size_too(pantry_db: Database) -> None:
    result = await confirm_items(
        [
            ConfirmItem(
                name="vanilla pods",
                quantity=1,
                unit="jar",
                category="spice",
                package_amount=0.0001,
                package_amount_unit="g",
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.failed_count == 1 and "at least 0.1" in (result.outcomes[0].error or "")
    ok = await confirm_items(
        [
            ConfirmItem(
                name="saffron",
                quantity=1,
                unit="jar",
                category="spice",
                package_amount=0.5,
                package_amount_unit="g",
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert ok.failed_count == 0


async def test_a_size_on_a_row_with_an_unknown_quantity_says_it_made_it_one(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="rice", quantity=None, unit="bag", category="grain")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "rice")
    assert row is not None and row["quantity"] is None
    result = await edit_pantry_item(
        int(row["id"]), {"package_amount": 500, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    assert result.item.quantity == 1.0
    assert (
        result.notes
        and "hadn't said how many" in result.notes[0]
        and "1 container of 500 g" in result.notes[0]
    )
    # A row whose quantity IS known says nothing of the kind.
    await _jar(pantry_db)
    jar = await _row(pantry_db, "peanut butter")
    assert jar is not None
    quiet = await edit_pantry_item(
        int(jar["id"]), {"package_amount": 450, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    assert quiet.notes == []


# --- what is left is kept on a 0.01 grid ------------------------------------------------------------------


async def test_ten_consecutive_cooks_leave_no_dust_and_no_drift_against_exact_arithmetic(
    pantry_db: Database,
) -> None:
    from decimal import Decimal

    await _jar(pantry_db, containers=6, size=450)  # 2700 g
    exact = Decimal("2700")
    draws = ["129.87", "31.31", "4.17", "0.04", "58.33", "12.5", "0.01", "99.99", "7.77", "33.33"]
    for text in draws:
        await remove_items(_draw_exact(float(text)), pantry_db=pantry_db, synonym_map={})
        exact -= Decimal(text)
        row = await _row(pantry_db, "peanut butter")
        assert row is not None
        assert row["remaining_amount"] == float(exact)  # the stored float IS the exact decimal result
        assert round(row["remaining_amount"], 2) == row["remaining_amount"]  # and carries no dust
    assert exact == Decimal("2322.68")


def _draw_exact(grams: float) -> list[RemovalItemInput]:
    return _draw(grams)


async def test_an_off_grid_size_snaps_the_amount_once_and_it_stays(pantry_db: Database) -> None:
    """2 jars of 450 g plus a jar of 1000 g: the averaged size is 633.33…, and what is left stays exact."""
    await _jar(pantry_db, containers=2, size=450)
    await confirm_items(
        [
            ConfirmItem(
                name="peanut butter",
                quantity=1,
                unit="jar",
                category="other",
                package_amount=1000,
                package_amount_unit="g",
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    assert row["package_amount"] == pytest.approx(1900 / 3) and row["remaining_amount"] == 1900.0
    for grams in (0.3, 0.3, 0.3):
        await remove_items(_draw(grams), pantry_db=pantry_db, synonym_map={})
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and after["remaining_amount"] == 1899.1 and after["quantity"] == 3.0


async def test_a_remainder_below_the_grid_reads_as_empty(pantry_db: Database) -> None:
    await _jar(pantry_db, containers=1, size=450)
    result = await remove_items(_draw(449.996), pantry_db=pantry_db, synonym_map={})
    assert result.details[0].deleted is True  # 0.004 g left is below the 0.01 grid: nothing left
    assert await _row(pantry_db, "peanut butter") is None


async def test_a_remainder_on_the_grid_is_not_empty(pantry_db: Database) -> None:
    await _jar(pantry_db, containers=1, size=450)
    await remove_items(_draw(449.99), pantry_db=pantry_db, synonym_map={})
    row = await _row(pantry_db, "peanut butter")
    assert row is not None and row["remaining_amount"] == 0.01 and row["quantity"] == 1.0


async def test_typing_less_than_the_grid_as_what_is_left_is_refused(pantry_db: Database) -> None:
    await _jar(pantry_db)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    with pytest.raises(PantryEditError) as refused:
        await edit_pantry_item(
            int(row["id"]), {"remaining_amount": 0.004}, pantry_db=pantry_db, synonym_map={}
        )
    assert refused.value.parameter == "remaining_amount" and "none left" in refused.value.message


async def test_existing_dust_is_cleaned_the_next_time_the_row_is_written(pantry_db: Database) -> None:
    await _jar(pantry_db, containers=1, size=450)
    row = await _row(pantry_db, "peanut butter")
    assert row is not None
    await pantry_db.execute(
        "UPDATE pantry SET remaining_amount = 191.44000000000005 WHERE id = ?", (row["id"],)
    )
    await edit_pantry_item(
        int(row["id"]), {"package_amount": 450, "package_unit": "g"}, pantry_db=pantry_db, synonym_map={}
    )
    after = await _row(pantry_db, "peanut butter")
    assert after is not None and after["remaining_amount"] == 191.44
