"""One definition of what a line takes: the cook and the check before it cannot disagree."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.pantry.deduction import amount_to_deduct, is_indivisible, package_draw, stated_of
from mealsight.pantry.depletion import PantryLedger
from mealsight.pantry.sufficiency import check_sufficiency


@pytest.mark.parametrize(
    ("canonical", "raw", "unit", "indivisible"),
    [
        ("egg", "Eggs", None, True),
        ("free range egg", "Free-range Egg, Beaten", None, True),
        ("egg yolk", "Egg Yolks", None, True),
        ("tomato", "Tomatoes", None, False),  # the same unit as an egg, and divisible
        ("onion", "Onion", None, False),
        ("red pepper", "Red Pepper", None, False),
        ("garlic", "Garlic", "clove", False),
        ("tomato", "Chopped Tomatoes", "can", True),  # a can is opened whole, whatever is in it
        ("chickpea", "Chickpeas", "can", True),
        ("potato", "Potatoes", "packet", True),
        ("tomato", "Tomato", "slice", False),  # slice and stick are left out, pending a decision
        ("celery", "Celery", "stick", False),
        ("chicken stock", "Chicken Stock Cube", None, True),  # the synonym table folds the cube into stock
        ("vegetable stock", "vegetable stock cube", None, True),
        ("chicken stock", "Chicken Stock", "cup", False),  # the litre of stock is a volume, never whole
        ("feta cheese", "Cubed Feta cheese", None, False),
        ("egg", "Beaten Egg", "cup", False),  # a measure of egg goes through the density
        ("egg plant", "Egg Plants", None, False),  # the word egg is not the ingredient
    ],
)
def test_what_is_used_whole(canonical: str, raw: str, unit: str | None, indivisible: bool) -> None:
    assert is_indivisible(canonical, raw, unit) is indivisible


def test_half_an_egg_comes_off_as_one_and_a_quarter_of_a_tomato_as_a_quarter() -> None:
    egg = amount_to_deduct(1.0, 0.5, canonical="egg", raw_name="Eggs", unit=None)
    tomato = amount_to_deduct(1.0, 0.25, canonical="tomato", raw_name="Tomato", unit=None)
    assert (egg.exact, egg.amount, egg.rounded_up) == (0.5, 1.0, True)
    assert (tomato.exact, tomato.amount, tomato.rounded_up) == (0.25, 0.25, False)


def test_a_whole_number_of_eggs_is_not_called_rounded() -> None:
    three = amount_to_deduct(3.0, 1.0, canonical="egg", raw_name="Eggs", unit=None)
    assert (three.amount, three.rounded_up) == (3.0, False)
    float_noise = amount_to_deduct(1.0, 0.1 * 30 / 3, canonical="egg", raw_name="Eggs", unit=None)
    assert float_noise.amount == 1.0


def _lines(name: str, quantity: float, unit: str | None = None) -> list[dict[str, Any]]:
    return [{"name": name, "quantity": quantity, "unit": unit, "importance": "important"}]


def test_the_check_and_the_cook_ask_for_the_same_amount_across_servings() -> None:
    for servings in (1, 2, 3, 4, 6, 8):
        for canonical, raw, quantity, unit in (
            ("egg", "Eggs", 3.0, None),
            ("tomato", "Tomatoes", 3.0, None),
            ("tomato", "Chopped Tomatoes", 1.0, "can"),
        ):
            factor = servings / 4
            wanted = amount_to_deduct(quantity, factor, canonical=canonical, raw_name=raw, unit=unit).amount
            result = check_sufficiency(
                _lines(raw, quantity, unit),
                [{"name": canonical, "recipe_name": raw}],
                [{"name": canonical, "quantity": 100.0, "unit": unit}],
                servings=servings,
                servings_base=4,
            )
            assert result.short == []
            assert result.checked[0].need == wanted, (canonical, servings)


def test_two_days_each_needing_half_an_egg_against_one_egg_run_out_on_the_second() -> None:
    """Each day takes a whole egg, as the cook will, so one egg does not cover two cooks."""
    ledger = PantryLedger([{"name": "egg", "quantity": 1.0, "unit": None}])
    lines = _lines("Eggs", 1.0)  # a recipe for 4 that needs one egg: half an egg at 2 servings
    names = [{"name": "egg", "recipe_name": "Eggs"}]

    first = ledger.day(0, lines, names, servings=2, servings_base=4, cookable=True)
    second = ledger.day(1, lines, names, servings=2, servings_base=4, cookable=True)

    assert first.now == []
    assert [(r.name, r.need, r.left, r.exact_need, r.used_by) for r in second.now] == [
        ("Eggs", 1.0, 0.0, 0.5, [0])
    ]


def test_two_days_each_needing_half_a_tomato_share_one_tomato() -> None:
    ledger = PantryLedger([{"name": "tomato", "quantity": 1.0, "unit": None}])
    lines = _lines("Tomato", 1.0)
    names = [{"name": "tomato", "recipe_name": "Tomato"}]
    first = ledger.day(0, lines, names, servings=2, servings_base=4, cookable=True)
    second = ledger.day(1, lines, names, servings=2, servings_base=4, cookable=True)
    assert first.now == [] and second.now == []


_TIN = {"stated_amount": 400.0, "stated_unit": "g", "quantity": 1.0}


def test_a_tin_that_states_its_weight_converts_to_a_gram_container_exactly() -> None:
    draw = package_draw(1.0, "tin", "tomato", "g", stated=stated_of(_TIN))
    assert draw is not None and (draw.amount, draw.approximate) == (400.0, False)


def test_the_stated_weight_scales_with_the_amount_taken_and_a_stated_volume_becomes_grams_by_density() -> (
    None
):
    assert package_draw(2.0, "tin", "tomato", "g", stated=(800.0, "g", 2.0)) is not None
    assert package_draw(2.0, "tin", "tomato", "g", stated=(800.0, "g", 2.0)).amount == 800.0  # type: ignore[union-attr]
    milk = package_draw(1.0, "can", "milk", "g", stated=(400.0, "ml", 1.0))
    assert milk is not None and milk.amount == pytest.approx(400 * 245 / 236.5882365, rel=1e-3)


def test_a_bare_count_that_states_its_weight_draws_that_weight_not_a_typical_size() -> None:
    """ "2 (460g)" chicken legs against a tracked weight: 460 g as written."""
    draw = package_draw(2.0, None, "chicken leg", "g", stated=(460.0, "g", 2.0))
    assert draw is not None and (draw.amount, draw.approximate) == (460.0, False)


def test_a_stated_weight_is_ignored_for_a_line_that_already_has_a_measuring_unit() -> None:
    """ "1 pound (455 grams)" is a pound: the bracket repeats it, and the unit decides."""
    draw = package_draw(1.0, "lb", "cheese", "g", stated=(455.0, "g", 1.0))
    assert draw is not None and draw.amount == pytest.approx(453.59237)


def test_no_stated_weight_and_no_other_way_is_still_no_conversion() -> None:
    assert package_draw(1.0, "tin", "mystery", "g") is None


def test_stated_of_needs_an_amount_a_unit_and_a_quantity() -> None:
    assert stated_of({"stated_amount": 400, "stated_unit": "g", "quantity": 1}) == (400.0, "g", 1.0)
    assert stated_of({"quantity": 1}) is None
    assert stated_of({"stated_amount": 400, "stated_unit": "g", "quantity": None}) is None
    assert stated_of({"stated_amount": 400, "stated_unit": "g", "quantity": 0}) is None


def test_the_check_before_the_cook_reads_a_tin_the_way_the_cook_does() -> None:
    line = {
        "name": "Chopped tomatoes",
        "quantity": 1.0,
        "unit": "tin",
        "stated_amount": 400.0,
        "stated_unit": "g",
    }
    rows = [
        {
            "name": "tomato",
            "quantity": 3.0,
            "unit": "tin",
            "package_amount": 400.0,
            "package_unit": "g",
            "remaining_amount": 1200.0,
        }
    ]
    result = check_sufficiency(
        [line], [{"name": "tomato", "recipe_name": "Chopped tomatoes"}], rows, servings=4, servings_base=4
    )
    (checked,) = result.checked
    assert (checked.status, checked.need, checked.have, checked.unit) == ("sufficient", 400.0, 1200.0, "g")
    assert not checked.approximate
