"""Tests for mealsight.recipe_engine.scaling.scale_recipe."""

from __future__ import annotations

import pytest

from mealsight.db.connection import Database
from mealsight.recipe_engine.scaling import scale_recipe
from tests.test_recipe_engine.conftest import insert_recipe


async def test_scaling_produces_a_fraction_not_a_decimal(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {
                "name": "flour",
                "quantity": 1.0,
                "unit": "cup",
                "importance": "important",
                "raw_measure": "1 cup",
            }
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=2)

    assert scaled.ingredients[0].quantity_display == "1/2"
    assert scaled.ingredients[0].unit == "cup"


async def test_countable_item_never_scales_to_a_fraction(recipe_db: Database) -> None:
    # 1.5 cloves at servings_base=4, scaled to 1 serving: 1.5 * 0.25 = 0.375
    # — must round to a whole clove, never "3/8".
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {
                "name": "garlic",
                "quantity": 1.5,
                "unit": "clove",
                "importance": "important",
                "raw_measure": "1 1/2 cloves",
            }
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=1)

    assert scaled.ingredients[0].quantity_display == "1"
    assert "/" not in scaled.ingredients[0].quantity_display


async def test_bare_count_with_no_unit_rounds_to_whole(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {"name": "onion", "quantity": 1.0, "unit": None, "importance": "important", "raw_measure": "1"}
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=8)

    assert scaled.ingredients[0].quantity_display == "2"


async def test_to_taste_and_dash_quantities_are_left_unscaled(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {
                "name": "salt",
                "quantity": None,
                "unit": None,
                "importance": "optional",
                "raw_measure": "to taste",
            },
            {
                "name": "cinnamon",
                "quantity": 1.0,
                "unit": "dash",
                "importance": "optional",
                "raw_measure": "1 dash",
            },
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=12)

    salt, cinnamon = scaled.ingredients
    assert salt.quantity_display is None
    assert cinnamon.quantity_display == "1"
    assert cinnamon.unit == "dash"


async def test_cook_time_unadjusted_within_the_normal_scaling_band(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        cook_time_minutes=30,
        ingredients=[
            {"name": "onion", "quantity": 1.0, "unit": None, "importance": "important", "raw_measure": "1"}
        ],
    )

    # scale factor 1.5 — within [0.5, 2.0], no adjustment.
    scaled = await scale_recipe(recipe_db, "1", target_servings=6)

    assert scaled.cook_time_adjusted is False
    assert scaled.cook_time_minutes == 30
    assert scaled.cook_time_note is None


async def test_cook_time_adjusted_above_2x_scale_factor(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        cook_time_minutes=30,
        ingredients=[
            {"name": "onion", "quantity": 1.0, "unit": None, "importance": "important", "raw_measure": "1"}
        ],
    )

    # scale factor 3.0 — above the 2.0x threshold.
    scaled = await scale_recipe(recipe_db, "1", target_servings=12)

    assert scaled.cook_time_adjusted is True
    assert scaled.cook_time_minutes != 30
    assert scaled.cook_time_note is not None


async def test_raises_for_non_positive_target_servings(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {"name": "onion", "quantity": 1.0, "unit": None, "importance": "important", "raw_measure": "1"}
        ],
    )

    with pytest.raises(ValueError):
        await scale_recipe(recipe_db, "1", target_servings=0)


@pytest.mark.parametrize(
    ("quantity", "unit", "factor", "display", "shown_unit"),
    [
        (0.25, "cup", 0.25, "1", "tbsp"),  # 1/16 cup used to render as "0 cup"
        (0.25, "cup", 0.5, "2", "tbsp"),  # 1/8 cup reads as 2 tbsp
        (1.0, "cup", 0.03, "1 1/2", "tsp"),  # cup -> tbsp -> tsp
        (0.5, "tbsp", 0.5, "3/4", "tsp"),
        (0.25, "tsp", 0.25, "1", "pinch"),  # 1/16 tsp used to render as "0 tsp"
        (1.0, "tsp", 0.05, "1", "pinch"),
        (1.0, "lb", 0.1, "1 5/8", "oz"),
        (0.25, "oz", 0.25, "2", "g"),  # 1/16 oz is about 2 g, not a pinch
        (0.5, "oz", 0.5, "1/4", "oz"),
        (1.0, "l", 0.1, "100", "ml"),
        (1.0, "kg", 0.2, "200", "g"),
        (2.0, "g", 0.1, "1", "pinch"),
        (1.0, "ml", 0.25, "1", "dash"),
        # Amounts already readable in their own unit are left exactly as they were.
        (1.0, "cup", 0.5, "1/2", "cup"),
        (1.5, "cup", 0.25, "3/8", "cup"),
        (0.25, "tsp", 0.5, "1/8", "tsp"),
        (4.0, "cup", 0.25, "1", "cup"),
    ],
)
async def test_a_measure_too_small_for_its_unit_steps_down_and_is_never_zero(
    recipe_db: Database, quantity: float, unit: str, factor: float, display: str, shown_unit: str
) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=100,
        ingredients=[
            {"name": "x", "quantity": quantity, "unit": unit, "importance": "important", "raw_measure": ""}
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=int(100 * factor))

    assert (scaled.ingredients[0].quantity_display, scaled.ingredients[0].unit) == (display, shown_unit)
    assert scaled.ingredients[0].quantity_display != "0"


async def test_the_stepped_down_amount_is_the_same_amount(recipe_db: Database) -> None:
    """Stepping down changes the unit, not the quantity: 1/16 cup is 1 tbsp, to the eighth of a tsp."""
    from fractions import Fraction

    per = {"cup": 48.0, "tbsp": 3.0, "tsp": 1.0}  # in teaspoons
    for quantity, unit, servings in [(1.0, "cup", 3), (0.5, "cup", 7), (2.0, "tbsp", 11), (0.75, "cup", 5)]:
        await insert_recipe(
            recipe_db,
            recipe_id="s",
            name="S",
            servings_base=100,
            ingredients=[
                {
                    "name": "x",
                    "quantity": quantity,
                    "unit": unit,
                    "importance": "important",
                    "raw_measure": "",
                }
            ],
        )
        got = (await scale_recipe(recipe_db, "s", target_servings=servings)).ingredients[0]
        assert got.unit in per
        text = got.quantity_display or ""
        parts = text.split()
        shown = sum(Fraction(p) for p in parts)
        actual_tsp = quantity * servings / 100 * per[unit]
        assert abs(float(shown) * per[got.unit] - actual_tsp) <= 0.5 * per[got.unit] / 8 + 1e-9
        await recipe_db.execute("DELETE FROM recipes WHERE id = 's'")


async def test_splash_is_left_unscaled_like_a_dash(recipe_db: Database) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {"name": "oil", "quantity": 1.0, "unit": "splash", "importance": "optional", "raw_measure": ""}
        ],
    )

    scaled = await scale_recipe(recipe_db, "1", target_servings=1)

    assert (scaled.ingredients[0].quantity_display, scaled.ingredients[0].unit) == ("1", "splash")


def _line(name: str, quantity: float, unit: str | None) -> dict[str, object]:
    return {"name": name, "quantity": quantity, "unit": unit, "importance": "important", "raw_measure": "x"}


async def test_a_counted_name_and_a_unit_are_made_to_agree_with_the_scaled_quantity(
    recipe_db: Database,
) -> None:
    await insert_recipe(
        recipe_db,
        recipe_id="agree",
        name="Test",
        servings_base=1,
        ingredients=[
            _line("Tomatoes", 1, None),
            _line("Egg", 1, None),
            _line("Parsley", 1, "bunch"),
            _line("Flour", 2, "cup"),
        ],
    )
    one = await scale_recipe(recipe_db, "agree", target_servings=1)
    three = await scale_recipe(recipe_db, "agree", target_servings=3)

    assert [(i.unit_text, i.name_text) for i in one.ingredients] == [
        (None, "Tomato"),  # "1 Tomatoes" was the bug
        (None, "Egg"),
        ("bunch", "Parsley"),
        ("cups", "Flour"),
    ]
    assert [(i.unit_text, i.name_text) for i in three.ingredients] == [
        (None, "Tomatoes"),
        (None, "Eggs"),
        ("bunches", "Parsley"),
        ("cups", "Flour"),  # a measured name is never counted
    ]
    assert one.ingredients[0].name == "Tomatoes"  # what the recipe wrote is kept
