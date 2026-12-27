"""Tests for mealsight.recipe_engine.nutrition.calculate_nutrition."""

from __future__ import annotations

import pytest

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.recipe_engine.nutrition import calculate_nutrition
from tests.test_recipe_engine.conftest import insert_nutrition, insert_recipe


async def test_coverage_is_reported_and_labeled_partial(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "chicken", calories=165, protein=31, carbs=0, fat=3.6)
    # "rice" deliberately has no nutrition row.
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[
            {
                "name": "chicken",
                "quantity": 100.0,
                "unit": "g",
                "importance": "critical",
                "raw_measure": "100g",
            },
            {
                "name": "rice",
                "quantity": 100.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "100g",
            },
        ],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.ingredients_covered == 1
    assert result.ingredients_total == 2
    assert result.coverage_pct == 50.0
    assert "of 2 ingredients" in result.coverage_note
    assert "50%" in result.coverage_note


async def test_tags_suppressed_below_80_percent_coverage(recipe_db: Database) -> None:
    # A single, fully-covered, genuinely high-protein ingredient — but
    # three other ingredients have no nutrition data, dragging coverage
    # to 25%, well under the 80% bar tags require.
    await insert_nutrition(recipe_db, "chicken breast", calories=165, protein=31, carbs=0, fat=3.6)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[
            {
                "name": "chicken breast",
                "quantity": 200.0,
                "unit": "g",
                "importance": "critical",
                "raw_measure": "200g",
            },
            {
                "name": "mystery a",
                "quantity": 100.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "100g",
            },
            {
                "name": "mystery b",
                "quantity": 100.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "100g",
            },
            {
                "name": "mystery c",
                "quantity": 100.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "100g",
            },
        ],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.coverage_pct == 25.0
    assert result.protein_g > settings.high_protein_threshold_g  # the underlying value really is high
    assert result.tags == [], "a tag derived from incomplete data must be suppressed, not shown anyway"


async def test_tags_applied_when_coverage_exceeds_80_percent(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "chicken breast", calories=165, protein=31, carbs=0, fat=3.6)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[
            {
                "name": "chicken breast",
                "quantity": 200.0,
                "unit": "g",
                "importance": "critical",
                "raw_measure": "200g",
            },
        ],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.coverage_pct == 100.0
    assert "high_protein" in result.tags


async def test_per_serving_values_do_not_depend_on_requested_servings(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28.2, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=4,
        ingredients=[
            {
                "name": "rice",
                "quantity": 800.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "800g",
            },
        ],
    )

    # 800g rice for 4 servings = 1,040 kcal for the dish = 260 kcal per
    # serving, whether 1, 2 or 4 servings are requested. (Previously this
    # divided the base-quantity total by the REQUESTED servings, giving
    # 1,040 / 1 = 1,040 kcal "per serving" for a 1-serving request.)
    for requested in (1, 2, 4):
        result = await calculate_nutrition(recipe_db, "1", servings=requested)
        assert result.calories == 260.0, requested
        assert result.servings == requested


@pytest.mark.parametrize("servings_base", [1, 2, 4, 6])
async def test_per_serving_is_constant_across_servings_base_and_request(
    recipe_db: Database, servings_base: int
) -> None:
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28.2, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=servings_base,
        ingredients=[
            {
                "name": "rice",
                "quantity": 200.0 * servings_base,
                "unit": "g",
                "importance": "important",
                "raw_measure": f"{200 * servings_base}g",
            },
        ],
    )

    # 200g of rice per base serving = 260 kcal per serving, always.
    results = [await calculate_nutrition(recipe_db, "1", servings=n) for n in (1, 2, 3, 4)]

    assert [r.calories for r in results] == [260.0, 260.0, 260.0, 260.0]


async def test_servings_base_one_recipe_is_unchanged_by_scaling(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28.2, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[
            {
                "name": "rice",
                "quantity": 200.0,
                "unit": "g",
                "importance": "important",
                "raw_measure": "200g",
            },
        ],
    )

    # One serving is 200g rice = 260 kcal; two servings is 400g, still
    # 260 kcal each.
    result = await calculate_nutrition(recipe_db, "1", servings=2)

    assert result.calories == 260.0


def _line(name: str, quantity: float | None, unit: str | None, raw: str) -> dict[str, object]:
    return {"name": name, "quantity": quantity, "unit": unit, "importance": "important", "raw_measure": raw}


async def test_a_bare_count_is_left_out_not_given_an_invented_weight(recipe_db: Database) -> None:
    """Found 2026-12-27: a bare count counted as 100 g, so "12 cashew nuts" were 1.2 kg and
    Chakchouka's 4 eggs were 400 g. A line that says how many but not how heavy is not counted,
    and coverage says so."""
    await insert_nutrition(recipe_db, "olive oil", calories=884, protein=0, carbs=0, fat=100)
    await insert_nutrition(recipe_db, "egg", calories=143, protein=12.6, carbs=0.7, fat=9.5)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("olive oil", 2.0, "tbsp", "2 tbsp"), _line("egg", 4.0, None, "4")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(884 * 0.30)  # 2 tbsp = 30 g of oil; the eggs add nothing
    assert result.protein_g == 0.0
    assert (result.ingredients_covered, result.ingredients_total, result.coverage_pct) == (1, 2, 50.0)
    assert "1 of 2 ingredients" in result.coverage_note


async def test_a_recipe_of_only_bare_counts_reports_no_figure_and_zero_coverage(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "egg", calories=143, protein=12.6, carbs=0.7, fat=9.5)
    await insert_recipe(
        recipe_db, recipe_id="1", name="Test", servings_base=1, ingredients=[_line("egg", 3.0, None, "3")]
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert (result.calories, result.ingredients_covered, result.coverage_pct) == (0.0, 0, 0.0)
    assert result.tags == []


@pytest.mark.parametrize("quantity", [None, 0.0])
async def test_a_line_with_no_quantity_is_not_counted(recipe_db: Database, quantity: float | None) -> None:
    await insert_nutrition(recipe_db, "salt", calories=0, protein=0, carbs=0, fat=0)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("salt", quantity, "tsp", "")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.coverage_pct == (0.0 if quantity is None else 100.0)


async def test_a_low_tag_needs_every_ingredient_counted_but_high_protein_does_not(
    recipe_db: Database,
) -> None:
    """With a line left out every total is a floor. A floor can show "at least 25 g protein" but can never
    show "under 400 kcal": 9 of 10 lines counted keeps high_protein and loses the two low tags."""
    await insert_nutrition(recipe_db, "chicken", calories=165, protein=31, carbs=0, fat=3.6)
    counted = [_line("chicken", 100.0, "g", "100g")]
    for n in range(8):
        await insert_nutrition(recipe_db, f"herb {n}", calories=1, protein=0, carbs=0, fat=0)
        counted.append(_line(f"herb {n}", 1.0, "tsp", "1 tsp"))
    await insert_recipe(recipe_db, recipe_id="all", name="All", servings_base=1, ingredients=counted)
    await insert_recipe(
        recipe_db,
        recipe_id="floor",
        name="Floor",
        servings_base=1,
        ingredients=[*counted, _line("unweighed", 2.0, None, "2")],
    )

    complete = await calculate_nutrition(recipe_db, "all", servings=1)
    floor = await calculate_nutrition(recipe_db, "floor", servings=1)

    assert complete.coverage_pct == 100.0
    assert complete.tags == ["high_protein", "low_carb", "low_calorie"]
    assert floor.ingredients_covered == 9 and floor.ingredients_total == 10
    assert floor.tags == ["high_protein"]
