"""No path may create a fraction of something the cook never splits; divisible things keep their fractions."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.deduction import whole_only_problem
from mealsight.pantry.edit import PantryEditError, edit_pantry_item
from mealsight.pantry.grocery_edit import add_grocery_item, edit_grocery_item
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.update import update_pantry


async def _row(db: Database, name: str) -> dict[str, object]:
    row = await db.fetch_one("SELECT * FROM pantry WHERE name = ?", (name,))
    assert row is not None
    return dict(row)


async def _stock(db: Database, name: str, quantity: float, unit: str | None, category: str = "other") -> int:
    result = await confirm_items(
        [ConfirmItem(name=name, quantity=quantity, unit=unit, category=category)],
        pantry_db=db,
        synonym_map={},
    )
    assert result.failed_count == 0, result.outcomes
    row = await db.fetch_one("SELECT id FROM pantry ORDER BY last_seen_date DESC, id DESC LIMIT 1")
    assert row is not None
    return int(row["id"])


@pytest.mark.parametrize(
    ("quantity", "canonical", "raw", "unit", "refused"),
    [
        (1.5, "egg", "Eggs", None, True),
        (0.5, "egg yolk", "egg yolk", "count", True),
        (2.5, "tomato", "Chopped Tomatoes", "can", True),  # a can is used whole whatever is in it
        (1.25, "chicken stock", "Chicken Stock Cube", None, True),  # a stock cube, by its written name
        (4.75, "tomato", "Tomatoes", None, False),  # divisible: the cook takes a quarter of one
        (2.5, "garlic", "Garlic", "clove", False),  # cloves deduct exactly (the Stage 2 decision)
        (2.0, "egg", "Eggs", None, False),
        (None, "egg", "Eggs", None, False),
    ],
)
def test_the_guard_reads_the_same_set_the_cook_does(
    quantity: float | None, canonical: str, raw: str, unit: str | None, refused: bool
) -> None:
    assert (whole_only_problem(quantity, canonical=canonical, raw_name=raw, unit=unit) is not None) is refused


def test_the_message_says_why() -> None:
    message = whole_only_problem(1.5, canonical="egg", raw_name="egg", unit="count")
    assert message is not None and "used whole" in message and "whole number" in message and "1.5" in message


async def test_editing_an_egg_count_to_a_fraction_is_refused_and_a_tomato_may_be_fractional(
    pantry_db: Database,
) -> None:
    egg = await _stock(pantry_db, "egg", 6, "count", "protein")
    tomato = await _stock(pantry_db, "tomato", 6, "count", "vegetable")
    for bad in (0.5, 2.25):
        with pytest.raises(PantryEditError) as refused:
            await edit_pantry_item(egg, {"quantity": bad}, pantry_db=pantry_db, synonym_map={})
        assert refused.value.parameter == "quantity" and "used whole" in refused.value.message
    assert (await _row(pantry_db, "egg"))["quantity"] == 6.0
    await edit_pantry_item(egg, {"quantity": 5}, pantry_db=pantry_db, synonym_map={})
    await edit_pantry_item(tomato, {"quantity": 4.75}, pantry_db=pantry_db, synonym_map={})
    assert (await _row(pantry_db, "tomato"))["quantity"] == 4.75


async def test_making_a_row_a_can_while_it_holds_a_fraction_is_refused(pantry_db: Database) -> None:
    tomato = await _stock(pantry_db, "tomato", 4.5, "count", "vegetable")
    with pytest.raises(PantryEditError):
        await edit_pantry_item(tomato, {"unit": "can"}, pantry_db=pantry_db, synonym_map={})
    assert (await _row(pantry_db, "tomato"))["unit"] == "count"


async def test_an_old_fractional_egg_row_can_still_have_its_other_fields_edited(pantry_db: Database) -> None:
    """Existing data is reported, not blocked: a new expiry date on 10.5 eggs goes through."""
    egg = await _stock(pantry_db, "egg", 6, "count", "protein")
    await pantry_db.execute("UPDATE pantry SET quantity = 10.5 WHERE id = ?", (egg,))
    await edit_pantry_item(
        egg,
        {"category": "protein", "expiry_date": (date.today() + timedelta(days=30)).isoformat()},
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert (await _row(pantry_db, "egg"))["quantity"] == 10.5


async def test_adding_a_fractional_egg_is_refused_whether_new_or_added_to_a_row(pantry_db: Database) -> None:
    for quantity in (1.5, 0.25):
        result = await confirm_items(
            [ConfirmItem(name="egg", quantity=quantity, unit="count", category="protein")],
            pantry_db=pantry_db,
            synonym_map={},
        )
        assert result.failed_count == 1 and "used whole" in (result.outcomes[0].error or "")
    assert await pantry_db.fetch_one("SELECT 1 FROM pantry WHERE name = 'egg'") is None
    await _stock(pantry_db, "egg", 4, "count", "protein")
    result = await confirm_items(
        [ConfirmItem(name="egg", quantity=0.25, unit="count", category="protein")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.failed_count == 1
    assert (await _row(pantry_db, "egg"))["quantity"] == 4.0


async def test_adding_a_fractional_tomato_still_works(pantry_db: Database) -> None:
    await _stock(pantry_db, "tomato", 2.5, "count", "vegetable")
    await _stock(pantry_db, "tomato", 2.25, "count", "vegetable")
    assert (await _row(pantry_db, "tomato"))["quantity"] == 4.75


async def test_the_unit_is_taken_from_the_row_when_the_add_does_not_name_one(pantry_db: Database) -> None:
    """ "+0.5 tins" onto a row counted in tins: the row's own unit decides, not the blank one typed."""
    await _stock(pantry_db, "chopped tomatoes", 2, "tin", "vegetable")
    result = await confirm_items(
        [ConfirmItem(name="chopped tomatoes", quantity=0.5, unit=None, category="vegetable")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.failed_count == 1


async def test_a_grocery_line_for_a_fraction_of_an_egg_is_refused_and_a_tomato_line_is_not(
    pantry_db: Database,
) -> None:
    with pytest.raises(PantryEditError) as refused:
        await add_grocery_item("egg", 1.5, "count", pantry_db=pantry_db, synonym_map={})
    assert refused.value.parameter == "quantity"
    await add_grocery_item("egg", 2, "count", pantry_db=pantry_db, synonym_map={})
    await add_grocery_item("tomato", 2.5, None, pantry_db=pantry_db, synonym_map={})
    lst = await pantry_db.fetch_one("SELECT id FROM grocery_lists WHERE status = 'active'")
    assert lst is not None
    with pytest.raises(PantryEditError):
        await edit_grocery_item(int(lst["id"]), "egg", {"quantity": 2.5}, pantry_db=pantry_db, synonym_map={})
    await edit_grocery_item(int(lst["id"]), "tomato", {"quantity": 3.25}, pantry_db=pantry_db, synonym_map={})


async def test_a_photo_sighting_of_a_fraction_of_something_used_whole_is_rounded_and_says_so(
    pantry_db: Database,
) -> None:
    """The sighting is kept (a whole observation is not lost to protect one field): 1.5 packets becomes 2."""

    def seen(name: str, quantity: float, unit: str, category: str) -> PantryItemInput:
        return PantryItemInput(
            name=name, quantity=quantity, unit=unit, category=category, freshness_status="fresh"
        )

    result = await update_pantry(
        [
            seen("yeast", 1.5, "packet", "other"),
            seen("egg", 2.5, "count", "protein"),
            seen("tomato", 2.5, "count", "vegetable"),
            seen("egg yolk", 0.4, "count", "protein"),
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    by_name = {d.canonical_name: d for d in result.details}
    assert (by_name["yeast"].quantity_after, by_name["yeast"].rounded_from) == (2.0, 1.5)
    assert (by_name["egg"].quantity_after, by_name["egg"].rounded_from) == (3.0, 2.5)  # halves round up
    assert (by_name["egg yolk"].quantity_after, by_name["egg yolk"].rounded_from) == (1.0, 0.4)  # never to 0
    assert (by_name["tomato"].quantity_after, by_name["tomato"].rounded_from) == (2.5, None)  # divisible
    assert (await _row(pantry_db, "yeast"))["quantity"] == 2.0


async def test_a_sighting_added_to_a_row_rounds_before_it_adds(pantry_db: Database) -> None:
    await _stock(pantry_db, "egg", 4, "count", "protein")
    result = await update_pantry(
        [
            PantryItemInput(
                name="egg", quantity=1.5, unit="count", category="protein", freshness_status="fresh"
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.details[0].rounded_from == 1.5
    assert (await _row(pantry_db, "egg"))["quantity"] == 6.0


async def test_a_sighting_of_a_tracked_row_does_not_claim_to_have_rounded_anything(
    pantry_db: Database,
) -> None:
    await confirm_items(
        [
            ConfirmItem(
                name="yeast",
                quantity=1,
                unit="packet",
                category="other",
                package_amount=7,
                package_amount_unit="g",
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    result = await update_pantry(
        [
            PantryItemInput(
                name="yeast", quantity=1.5, unit="packet", category="other", freshness_status="fresh"
            )
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.details[0].rounded_from is None and result.details[0].quantity_after == 1.0
