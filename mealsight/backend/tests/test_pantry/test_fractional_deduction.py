"""The pantry is a ledger of what you have: cooking deducts what the recipe used, counts included."""

from __future__ import annotations

import pytest

from mealsight.pantry.count_text import count_text
from mealsight.pantry.models import RemovalItemInput
from mealsight.pantry.remove import remove_items
from mealsight.pantry.unit_compat import COUNT_EXHAUSTED_BELOW
from tests.test_api.test_cook_quantities import pantry  # noqa: F401  (the pantry fixture)


async def _put(db, name: str, quantity: float, unit: str | None = "count") -> None:  # type: ignore[no-untyped-def]
    await db.execute(
        "INSERT INTO pantry (name, quantity, unit, category) VALUES (?, ?, ?, ?)",
        (name, quantity, unit, "produce"),
    )


async def _qty(db, name: str) -> float | None:  # type: ignore[no-untyped-def]
    row = await db.fetch_one("SELECT quantity FROM pantry WHERE name = ?", (name,))
    return None if row is None else float(row["quantity"])


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (4.75, "4 3/4"),
        (0.25, "1/4"),
        (5.0, "5"),
        (1.5, "1 1/2"),
        (0.125, "1/8"),
        (4.7501, "4 3/4"),
        (4.83, "4.83"),
    ],
)
def test_counts_read_in_eighths_and_never_pretend_to_be_an_eighth(value: float, text: str) -> None:
    assert count_text(value) == text


async def test_a_quarter_of_a_tomato_leaves_four_and_three_quarters(pantry) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    await _put(pantry, "tomato", 5.0)
    result = await remove_items([RemovalItemInput(name="tomato", quantity_used=0.25)], pantry_db=pantry)
    assert await _qty(pantry, "tomato") == 4.75
    assert result.details[0].quantity_remaining == 4.75 and not result.details[0].deleted


async def test_four_single_serving_cooks_consume_one_tomato_not_four(pantry) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    await _put(pantry, "tomato", 5.0)
    for _ in range(4):
        await remove_items([RemovalItemInput(name="tomato", quantity_used=0.25)], pantry_db=pantry)
    assert await _qty(pantry, "tomato") == 4.0


async def test_the_tail_is_swept_once_it_would_read_as_zero(pantry) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    await _put(pantry, "tomato", 0.3)
    first = await remove_items([RemovalItemInput(name="tomato", quantity_used=0.25)], pantry_db=pantry)
    assert first.details[0].deleted  # 0.05 left is under 1/16: used up
    assert first.details[0].quantity_removed == 0.25  # what was really used is what is recorded
    assert await _qty(pantry, "tomato") is None

    await _put(pantry, "onion", 0.375)
    second = await remove_items([RemovalItemInput(name="onion", quantity_used=0.25)], pantry_db=pantry)
    assert not second.details[0].deleted and await _qty(pantry, "onion") == 0.125  # an eighth is still there


async def test_float_dust_is_swept_too(pantry) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    await _put(pantry, "clove", 0.6)
    for used in (0.1, 0.2, 0.3):
        await remove_items([RemovalItemInput(name="clove", quantity_used=used)], pantry_db=pantry)
    assert await _qty(pantry, "clove") is None


async def test_a_measured_row_keeps_every_remainder(pantry) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    await _put(pantry, "olive oil", 0.03, "ml")  # a measure, not a count: nothing below a floor is swept
    await remove_items([RemovalItemInput(name="olive oil", quantity_used=0.01)], pantry_db=pantry)
    assert await _qty(pantry, "olive oil") == pytest.approx(0.02)


def test_the_floor_is_half_an_eighth() -> None:
    assert COUNT_EXHAUSTED_BELOW == 1 / 16
