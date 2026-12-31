"""Tests for mealsight.recipe_engine.nutrition.calculate_nutrition."""

from __future__ import annotations

import pytest

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.pantry.density import DENSITY_G_PER_ML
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
    # A fully-covered, genuinely high-protein main ingredient, but one of four ingredients has no nutrition
    # data: 75% coverage is high enough to show figures and under the 80% bar tags require.
    await insert_nutrition(recipe_db, "chicken breast", calories=165, protein=31, carbs=0, fat=3.6)
    for name in ("basil", "thyme"):
        await insert_nutrition(recipe_db, name, calories=1, protein=0, carbs=0, fat=0)
    lines = [
        {**_line("chicken breast", 200.0, "g", "200g"), "importance": "critical"},
        _line("basil", 5.0, "g", "5g"),
        _line("thyme", 5.0, "g", "5g"),
        _line("mystery", 5.0, "g", "5g"),
    ]
    await insert_recipe(recipe_db, recipe_id="1", name="Test", servings_base=1, ingredients=lines)

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.coverage_pct == 75.0 and not result.withheld
    assert result.protein_g is not None and result.protein_g > settings.high_protein_threshold_g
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
    await insert_nutrition(recipe_db, "cashew nut", calories=553, protein=18, carbs=30, fat=44)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("olive oil", 2.0, "tbsp", "2 tbsp"), _line("cashew nut", 12.0, None, "12")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    oil_g = 2 * 14.78676478125 * DENSITY_G_PER_ML["olive oil"]  # 2 tbsp of oil at its own density, 27 g
    assert result.calories == pytest.approx(884 * oil_g / 100, abs=0.06)  # the eggs add nothing
    assert result.protein_g == 0.0
    assert (result.ingredients_covered, result.ingredients_total, result.coverage_pct) == (1, 2, 50.0)
    assert "1 of 2 ingredients" in result.coverage_note


async def test_a_recipe_of_only_bare_counts_gives_no_figure_and_says_which_ingredients(
    recipe_db: Database,
) -> None:
    await insert_nutrition(recipe_db, "cashew nut", calories=553, protein=18, carbs=30, fat=44)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("cashew nut", 3.0, None, "3")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.withheld and result.calories is None and result.protein_g is None
    assert (result.ingredients_covered, result.coverage_pct, result.tags) == (0, 0.0, [])
    assert result.unmeasured_ingredients == ["cashew nut"]
    assert "the recipe gives cashew nut as counts or measures rather than weights" in result.coverage_note
    assert result.unmeasured_no_weight == ["cashew nut"] and result.unmeasured_no_data == []
    assert "not your pantry" in result.coverage_note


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
        counted.append(_line(f"herb {n}", 1.0, "g", "1 g"))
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


async def test_a_bare_count_with_a_stated_weight_is_weighed_from_it(recipe_db: Database) -> None:
    """ "2 (460g) Chicken Legs" states 460 g for the pair; that is read, not guessed, and not multiplied."""
    await insert_nutrition(recipe_db, "chicken", calories=200, protein=20, carbs=0, fat=10)
    stated = {**_line("chicken", 2.0, None, "2 (460g)"), "stated_amount": 460.0, "stated_unit": "g"}
    await insert_recipe(recipe_db, recipe_id="1", name="Test", servings_base=1, ingredients=[stated])

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(200 * 4.6)
    assert (result.ingredients_covered, result.coverage_pct) == (1, 100.0)


def _critical(name: str, quantity: float | None, unit: str | None, raw: str) -> dict[str, object]:
    return {**_line(name, quantity, unit, raw), "importance": "critical"}


async def test_a_critical_ingredient_left_out_withholds_the_figure_even_at_high_coverage(
    recipe_db: Database,
) -> None:
    """Nine of ten lines counted (90%), but the tenth is the chicken: a total without it is not the dish."""
    await insert_nutrition(recipe_db, "chicken", calories=165, protein=31, carbs=0, fat=3.6)
    lines = [_critical("chicken", 4.0, None, "4")]  # a count with no weight: left out
    for n in range(9):
        await insert_nutrition(recipe_db, f"herb {n}", calories=1, protein=0, carbs=0, fat=0)
        lines.append(_line(f"herb {n}", 1.0, "g", "1 g"))
    await insert_recipe(recipe_db, recipe_id="1", name="Test", servings_base=1, ingredients=lines)

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.coverage_pct == 90.0 and result.withheld
    assert result.calories is None and result.tags == []
    assert result.coverage_note.startswith(
        "No nutrition figure for this recipe: the recipe gives chicken as counts or measures"
    )
    assert "%" not in result.coverage_note


async def test_a_critical_ingredient_with_no_nutrition_data_withholds_it_too(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("rice", 200.0, "g", "200g"), _critical("saffron mystery", 1.0, "g", "1g")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.withheld and result.unmeasured_ingredients == ["saffron mystery"]


async def test_a_half_covered_recipe_with_no_critical_line_left_out_still_gets_a_figure(
    recipe_db: Database,
) -> None:
    """The floor is "at least 50%": exactly half is shown (with its partial note), under half is not."""
    await insert_nutrition(recipe_db, "chicken", calories=165, protein=31, carbs=0, fat=3.6)
    await insert_nutrition(recipe_db, "cashew nut", calories=61, protein=1.5, carbs=14, fat=0.3)
    half = [_critical("chicken", 100.0, "g", "100g"), _line("cashew nut", 1.0, None, "1")]
    under = [
        _critical("chicken", 100.0, "g", "100g"),
        _line("cashew nut", 1.0, None, "1"),
        _line("cashew nut", 2.0, None, "2"),
    ]
    await insert_recipe(recipe_db, recipe_id="half", name="Half", servings_base=1, ingredients=half)
    await insert_recipe(recipe_db, recipe_id="under", name="Under", servings_base=1, ingredients=under)

    shown = await calculate_nutrition(recipe_db, "half", servings=1)
    withheld = await calculate_nutrition(recipe_db, "under", servings=1)

    assert shown.coverage_pct == 50.0 and not shown.withheld and shown.calories == pytest.approx(165.0)
    assert withheld.coverage_pct == pytest.approx(33.3, abs=0.1) and withheld.withheld
    assert (
        "the recipe gives cashew nut and cashew nut as counts or measures rather than weights"
        in withheld.coverage_note
    )
    assert "too much of it for a total to mean anything" in withheld.coverage_note


async def test_unmeasured_ingredients_list_the_most_important_first_and_the_note_names_four(
    recipe_db: Database,
) -> None:
    lines = [_line(f"minor {n}", 1.0, None, "1") for n in range(5)]
    lines.insert(2, _critical("the main thing", 1.0, None, "1"))
    await insert_recipe(recipe_db, recipe_id="1", name="Test", servings_base=1, ingredients=lines)

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.unmeasured_ingredients[0] == "the main thing"
    assert "the main thing, minor 0, minor 1, minor 2 and 2 more" in result.coverage_note
    assert "couldn't be measured" not in result.coverage_note


@pytest.mark.parametrize("unit", ["piece", "bunch", "packet", "slice", "handful"])
async def test_a_unit_whose_weight_depends_on_the_ingredient_is_left_out(
    recipe_db: Database, unit: str
) -> None:
    """ "2 sticks" of celery was 226 g (a US butter stick). The weight of a stick, slice, piece, bunch, packet
    or handful depends on what it is a stick of, so such a line is not weighed at all."""
    await insert_nutrition(recipe_db, "celery", calories=14, protein=0.7, carbs=3, fat=0.2)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("celery", 2.0, unit, f"2 {unit}")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.withheld and result.calories is None and result.unmeasured_ingredients == ["celery"]


@pytest.mark.parametrize(("unit", "grams"), [("clove", 3.0), ("can", 400.0), ("pinch", 0.3), ("dash", 0.5)])
async def test_the_conventional_countable_units_are_still_weighed(
    recipe_db: Database, unit: str, grams: float
) -> None:
    await insert_nutrition(recipe_db, "garlic", calories=100, protein=0, carbs=0, fat=0)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("garlic", 2.0, unit, f"2 {unit}")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(100 * 2 * grams / 100, abs=0.1)


async def test_a_volume_is_weighed_at_the_ingredients_own_density_not_as_water(recipe_db: Database) -> None:
    """Every volume used to be weighed at 240 g a cup, 15 g a tbsp, 5 g a tsp (water): a cup of flour counted
    twice, a teaspoon of cumin more than twice. A density from mealsight.pantry.density now decides."""
    await insert_nutrition(recipe_db, "all purpose flour", calories=364, protein=10, carbs=76, fat=1)
    await insert_nutrition(recipe_db, "cumin", calories=375, protein=18, carbs=44, fat=22)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("all purpose flour", 1.0, "cup", "1 cup"), _line("cumin", 2.0, "tsp", "2 tsp")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    flour_g = 236.5882365 * DENSITY_G_PER_ML["all purpose flour"]  # 120 g (King Arthur), not 240
    cumin_g = 2 * 4.92892159375 * DENSITY_G_PER_ML["cumin"]  # 4.2 g, not 10
    assert flour_g == pytest.approx(120.0)
    assert result.calories == pytest.approx((364 * flour_g + 375 * cumin_g) / 100, abs=0.06)
    assert (result.ingredients_covered, result.ingredients_total) == (2, 2)  # which lines count is unchanged


async def test_a_volume_with_no_density_is_left_out_like_a_bare_count(recipe_db: Database) -> None:
    """No flat 240 g a cup (that was water): a volume of something with no held density has no weight."""
    await insert_nutrition(recipe_db, "garam masala", calories=379, protein=15, carbs=45, fat=15)
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("rice", 100.0, "g", "100g"), _line("garam masala", 1.0, "tsp", "1 tsp")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert "garam masala" not in DENSITY_G_PER_ML
    assert result.calories == pytest.approx(130.0, abs=0.06)  # the spice adds nothing
    assert (result.ingredients_covered, result.ingredients_total) == (1, 2)
    assert result.unmeasured_no_weight == ["garam masala"] and not result.estimated


async def test_a_cup_of_unsalted_butter_is_weighed_as_a_cup_of_butter(recipe_db: Database) -> None:
    """A recipe whose butter line was left out ("at least") is whole once a cup is weighed: butter is 227 g a
    cup, salted or unsalted (the chart says they weigh the same); the unsalted FIGURES are still its own."""
    await insert_nutrition(recipe_db, "unsalted butter", calories=717, protein=0.9, carbs=0.1, fat=81)
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("rice", 100.0, "g", "100g"), _line("unsalted butter", 1.0, "cup", "1 cup")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert (result.ingredients_covered, result.ingredients_total) == (2, 2)
    assert not result.lower_bound and not result.estimated  # a chart weight, not a typical size
    assert result.calories == pytest.approx(130 + 717 * 2.27, abs=0.5)


def _stated(
    name: str, quantity: float, unit: str | None, raw: str, amount: float, stated_unit: str
) -> dict[str, object]:
    return {**_line(name, quantity, unit, raw), "stated_amount": amount, "stated_unit": stated_unit}


async def test_a_can_that_states_its_weight_is_weighed_from_it_not_at_the_400_g_default(
    recipe_db: Database,
) -> None:
    """Measured beats assumed: "1 - 14-ounce can" is 397 g, not the 400 g a can is assumed to hold."""
    await insert_nutrition(recipe_db, "condensed milk", calories=321, protein=8, carbs=54, fat=9)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_stated("Condensed Milk", 1.0, "can", "1 – 14-ounce can", 14.0, "oz")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(321 * 14 * 28.349523125 / 100, abs=0.06)  # 397 g
    assert not result.estimated  # a stated weight is not a typical size


async def test_a_can_with_no_stated_weight_still_counts_as_the_typical_400_g(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "condensed milk", calories=321, protein=8, carbs=54, fat=9)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("Condensed Milk", 1.0, "can", "1 can")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(321 * 4.0, abs=0.06) and result.estimated


async def test_a_stated_weight_beats_a_typical_size_for_a_count(recipe_db: Database) -> None:
    """ "2 (400g) onions" weigh 400 g as written, not 2 x a typical 110 g."""
    await insert_nutrition(recipe_db, "onion", calories=40, protein=1.1, carbs=9.3, fat=0.1)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_stated("Onion", 2.0, None, "2 (400g)", 400.0, "g")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.calories == pytest.approx(40 * 4.0, abs=0.06) and not result.estimated


async def test_a_count_with_a_usda_portion_is_weighed_at_a_typical_size_and_says_so(
    recipe_db: Database,
) -> None:
    await insert_nutrition(recipe_db, "onion", calories=40, protein=1.1, carbs=9.3, fat=0.1)
    await insert_nutrition(recipe_db, "rice", calories=130, protein=2.7, carbs=28, fat=0.3)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("rice", 100.0, "g", "100g"), _line("onion", 1.0, None, "1 large")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.estimated and result.typical_weights == ["onion"]
    assert result.calories == pytest.approx(130 + 40 * 150 / 100, abs=0.06)  # USDA: 1 large onion = 150 g
    assert "typical size" in result.coverage_note
    assert result.tags == []  # a claim is not made from a typical size


async def test_the_size_word_in_the_written_measure_picks_the_usda_size(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "onion", calories=100, protein=0, carbs=0, fat=0)
    grams = {}
    for size, expected in (("small", 70), ("large", 150), ("", 110)):
        await insert_recipe(
            recipe_db,
            recipe_id=size or "plain",
            name=size or "plain",
            servings_base=1,
            ingredients=[_line("onion", 1.0, None, f"1 {size}".strip())],
        )
        result = await calculate_nutrition(recipe_db, size or "plain", servings=1)
        grams[size] = result.calories
        assert result.calories == pytest.approx(expected, abs=0.06)
    assert grams["small"] < grams[""] < grams["large"]


async def test_a_line_that_does_not_fit_the_portion_is_not_weighed_as_one(recipe_db: Database) -> None:
    """ "4 lime leaves" is not 4 limes, and a bare "garlic" is not a number of cloves."""
    await insert_nutrition(recipe_db, "lime", calories=30, protein=0.7, carbs=11, fat=0.2)
    await insert_nutrition(recipe_db, "garlic", calories=149, protein=6, carbs=33, fat=0.5)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("lime", 4.0, None, "4 leaves"), _line("garlic", 2.0, None, "2")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert result.withheld and sorted(result.unmeasured_no_weight) == ["garlic", "lime"]


async def test_a_measure_that_is_a_property_of_the_food_is_not_an_estimate(recipe_db: Database) -> None:
    await insert_nutrition(recipe_db, "worcestershire sauce", calories=78, protein=0, carbs=19, fat=0)
    await insert_recipe(
        recipe_db,
        recipe_id="1",
        name="Test",
        servings_base=1,
        ingredients=[_line("worcestershire sauce", 2.0, "tbsp", "2 tbsp")],
    )

    result = await calculate_nutrition(recipe_db, "1", servings=1)

    assert not result.estimated and result.typical_weights == []  # USDA: 1 tbsp = 17 g
    assert result.calories == pytest.approx(78 * 2 * 17 / 100, abs=0.06)
