# ruff: noqa: E501  (long test names)
"""A quantity has an upper bound a kitchen can meet, and arithmetic that overflows fails loudly.

Found 2026-12-26: 999999 and 1e308 were accepted; adding 1e308 twice gave infinity, which the database kept and the
API reported as a null quantity (a row that looked "unknown" but was broken); a cook of 999999 servings was
recorded. MAX_QUANTITY is 100,000 (100 kg or 100 L in g or ml); servings made go to 100.
"""

from __future__ import annotations

import math
from datetime import date

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem, ConfirmResult, confirm_items
from mealsight.pantry.edit import PantryEditError, edit_pantry_item
from mealsight.pantry.limits import MAX_QUANTITY, quantity_problem, total_problem

TODAY = date(2026, 12, 12)


async def _add(db: Database, name: str, quantity: float | None, **kw: object) -> ConfirmResult:
    item = ConfirmItem(name=name, quantity=quantity, **kw)  # type: ignore[arg-type]
    return await confirm_items([item], pantry_db=db, synonym_map={}, today=TODAY)


async def _quantity(db: Database, name: str) -> float | None:
    row = await db.fetch_one("SELECT quantity FROM pantry WHERE name = ?", (name,))
    return None if row is None else row["quantity"]


# ---- the decisions ----


def test_the_bound_is_100_kg_or_100_litres_in_the_smallest_unit() -> None:
    assert MAX_QUANTITY == 100_000
    assert quantity_problem(100_000) is None
    assert quantity_problem(100_000.5) is not None


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_a_number_that_is_not_finite_is_never_a_quantity(value: float) -> None:
    assert quantity_problem(value) is not None


def test_a_sum_that_overflows_or_exceeds_the_bound_is_refused_not_written() -> None:
    assert total_problem(1e308, 1e308) is not None  # infinity
    assert total_problem(60_000, 60_000) is not None
    assert total_problem(60_000, 40_000) is None  # exactly the bound is fine
    assert total_problem(None, 5) is None
    assert "Replace" in (total_problem(60_000, 60_000) or "")


# ---- through the add path ----


@pytest.mark.parametrize("quantity", [999_999, 100_001, 1e308])
async def test_a_huge_quantity_is_refused_with_a_readable_reason(
    pantry_db: Database, quantity: float
) -> None:
    outcome = (await _add(pantry_db, "flour", quantity)).outcomes[0]
    assert outcome.status == "failed"
    assert "at most 100,000" in (outcome.error or "") and "kg" in (outcome.error or "")
    assert await _quantity(pantry_db, "flour") is None  # nothing was written


async def test_a_negative_and_zero_are_still_refused(pantry_db: Database) -> None:
    for quantity in (-5, 0):
        outcome = (await _add(pantry_db, "flour", quantity)).outcomes[0]
        assert outcome.status == "failed" and "more than 0" in (outcome.error or "")


async def test_the_largest_allowed_quantity_is_accepted(pantry_db: Database) -> None:
    assert (await _add(pantry_db, "flour", 100_000)).outcomes[0].status == "added"
    assert await _quantity(pantry_db, "flour") == 100_000


async def test_adding_to_a_row_until_it_would_overflow_is_refused_and_the_row_is_left_alone(
    pantry_db: Database,
) -> None:
    await _add(pantry_db, "flour", 60_000)
    outcome = (await _add(pantry_db, "flour", 60_000)).outcomes[0]
    assert outcome.status == "failed"
    assert "would make 120,000" in (outcome.error or "") and "Replace" in (outcome.error or "")
    assert await _quantity(pantry_db, "flour") == 60_000  # not null, not infinity, not 120,000


async def test_replace_can_still_set_a_value_inside_the_bound(pantry_db: Database) -> None:
    await _add(pantry_db, "flour", 60_000)
    outcome = (await _add(pantry_db, "flour", 90_000, mode="replace")).outcomes[0]
    assert outcome.status == "replaced" and await _quantity(pantry_db, "flour") == 90_000


async def test_a_packaged_amount_is_bounded_after_unit_conversion(pantry_db: Database) -> None:
    refused = (await _add(pantry_db, "oil", 1, package_amount=1000, package_amount_unit="kg")).outcomes[0]
    assert refused.status == "failed" and "The amount" in (refused.error or "")  # 1,000 kg = 1,000,000 g
    ok = (await _add(pantry_db, "oil", 1, package_amount=90, package_amount_unit="kg")).outcomes[0]
    assert ok.status == "added"


async def test_containers_times_size_cannot_exceed_the_bound(pantry_db: Database) -> None:
    outcome = (await _add(pantry_db, "oil", 5000, package_amount=500, package_amount_unit="g")).outcomes[0]
    assert outcome.status == "failed" and "The amount" in (outcome.error or "")


async def test_adding_packages_until_the_total_amount_would_overflow_is_refused(pantry_db: Database) -> None:
    await _add(pantry_db, "oil", 100, package_amount=500, package_amount_unit="g")  # 50,000 g
    outcome = (await _add(pantry_db, "oil", 150, package_amount=500, package_amount_unit="g")).outcomes[0]
    assert outcome.status == "failed" and "over the 100,000" in (outcome.error or "")
    row = await pantry_db.fetch_one("SELECT quantity, remaining_amount FROM pantry WHERE name = 'oil'")
    assert row is not None and row["quantity"] == 100 and row["remaining_amount"] == 50_000


# ---- through the edit path ----


async def test_editing_a_quantity_beyond_the_bound_is_refused(pantry_db: Database) -> None:
    await _add(pantry_db, "flour", 5)
    row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'flour'")
    assert row is not None
    for value in (1e308, 999_999):
        with pytest.raises(PantryEditError) as caught:
            await edit_pantry_item(row["id"], {"quantity": value}, pantry_db=pantry_db, synonym_map={})
        assert "at most 100,000" in caught.value.message
    assert await _quantity(pantry_db, "flour") == 5


async def test_renaming_into_a_row_whose_combined_quantity_would_overflow_is_refused(
    pantry_db: Database,
) -> None:
    await _add(pantry_db, "flour", 60_000)
    await _add(pantry_db, "sugar", 60_000)
    row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'sugar'")
    assert row is not None
    with pytest.raises(PantryEditError) as caught:
        await edit_pantry_item(row["id"], {"name": "flour"}, pantry_db=pantry_db, synonym_map={})
    assert caught.value.code == "conflict"
    assert await _quantity(pantry_db, "flour") == 60_000 and await _quantity(pantry_db, "sugar") == 60_000
