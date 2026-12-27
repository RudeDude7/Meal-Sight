"""Tests for mealsight.seed.recipe_parsing.parse_measure and split_steps."""

from __future__ import annotations

import pytest

from mealsight.seed.recipe_parsing import parse_measure, parse_stated_amount, split_steps


@pytest.mark.parametrize(
    ("raw", "expected_quantity", "expected_unit"),
    [
        ("1 tbsp", 1.0, "tbsp"),
        ("2 tablespoons", 2.0, "tbsp"),
        ("1/2 cup", 0.5, "cup"),
        ("3/4 tsp", 0.75, "tsp"),
        ("400g", 400.0, "g"),
        ("1kg", 1.0, "kg"),
        ("1 clove", 1.0, "clove"),
    ],
)
def test_parse_measure_plain_fractions_and_units(
    raw: str, expected_quantity: float, expected_unit: str
) -> None:
    quantity, unit = parse_measure(raw)
    assert quantity == pytest.approx(expected_quantity)
    assert unit == expected_unit


@pytest.mark.parametrize(
    ("raw", "expected_quantity"),
    [
        ("3 tbs", 3.0),
        ("1/2 tbs", 0.5),
        ("2 tblsp", 2.0),
        ("1 tbls", 1.0),
        ("1 tbs chopped", 1.0),
        ("3 tblsp chopped", 3.0),
        ("1 Tbs", 1.0),
    ],
)
def test_the_abbreviations_the_corpus_uses_for_a_tablespoon_are_a_tablespoon(
    raw: str, expected_quantity: float
) -> None:
    """Found 2026-12-27: "tbs", "tblsp" and "tbls" parsed with no unit on 268 lines of 134 recipes, so
    "2 tbs" of olive oil was a bare count of 2 (200 g of oil in the nutrition sum)."""
    quantity, unit = parse_measure(raw)
    assert quantity == pytest.approx(expected_quantity)
    assert unit == "tbsp"


@pytest.mark.parametrize(
    ("raw", "expected_unit"),
    [
        ("1 tbsp", "tbsp"),
        ("2 tablespoons", "tbsp"),
        ("1 tsp", "tsp"),
        ("1 teaspoon", "tsp"),
        ("1 tsps", "tsp"),
    ],
)
def test_the_new_tablespoon_spellings_do_not_capture_the_old_ones_or_the_teaspoon(
    raw: str, expected_unit: str
) -> None:
    assert parse_measure(raw)[1] == expected_unit


@pytest.mark.parametrize(
    ("raw", "expected_quantity"),
    [
        ("½ cup", 0.5),
        ("¼ tsp", 0.25),
        ("¾ cup", 0.75),
        ("1 ½ cups", 1.5),
        ("2¼ cups", 2.25),
    ],
)
def test_parse_measure_unicode_fractions(raw: str, expected_quantity: float) -> None:
    quantity, _unit = parse_measure(raw)
    assert quantity == pytest.approx(expected_quantity)


@pytest.mark.parametrize(
    ("raw", "expected_midpoint"),
    [
        ("2-3 tomatoes", 2.5),
        ("2 to 3 cloves", 2.5),
        ("1-2 tbsp", 1.5),
    ],
)
def test_parse_measure_ranges_take_midpoint(raw: str, expected_midpoint: float) -> None:
    quantity, _unit = parse_measure(raw)
    assert quantity == pytest.approx(expected_midpoint)


@pytest.mark.parametrize(
    "raw",
    ["2", "1 large", "3 chopped", "Salt and pepper"],
)
def test_parse_measure_missing_or_unrecognized_unit_is_none(raw: str) -> None:
    _quantity, unit = parse_measure(raw)
    assert unit is None


def test_parse_measure_dash_has_no_quantity_but_keeps_unit() -> None:
    quantity, unit = parse_measure("Dash")
    assert quantity is None
    assert unit == "dash"


def test_parse_measure_pinch_has_no_quantity_but_keeps_unit() -> None:
    quantity, unit = parse_measure("Pinch")
    assert quantity is None
    assert unit == "pinch"


@pytest.mark.parametrize("raw", ["To taste", "to taste", "", None])
def test_parse_measure_non_numeric_measures_are_fully_empty(raw: str | None) -> None:
    quantity, unit = parse_measure(raw)
    assert quantity is None
    assert unit is None


def test_split_steps_strips_step_prefixes() -> None:
    raw = "step 1\r\nDo the first thing.\r\n\r\nstep 2\r\nDo the second thing."
    assert split_steps(raw) == ["Do the first thing.", "Do the second thing."]


def test_split_steps_handles_plain_paragraphs_with_no_step_markers() -> None:
    raw = "Preheat the oven.\r\nMix the batter.\r\nBake for 20 minutes."
    assert split_steps(raw) == ["Preheat the oven.", "Mix the batter.", "Bake for 20 minutes."]


@pytest.mark.parametrize(
    ("raw", "quantity", "expected"),
    [
        ("2 (460g)", 2.0, (460.0, "g")),
        ("1 (400g) tin", 1.0, (400.0, "g")),
        ("3 rashers (100g) chopped dry-cured", 3.0, (100.0, "g")),
        ("2 x 400g tins", 2.0, (800.0, "g")),
        ("1 x 300ml", 1.0, (300.0, "ml")),
        ("1 (8 oz) pack", 1.0, (8.0, "oz")),
    ],
)
def test_a_bare_count_that_states_its_own_weight_keeps_it_as_written(
    raw: str, quantity: float, expected: tuple[float, str]
) -> None:
    """ "2 (460g) Chicken Legs" is 460 g of legs (the bracket is the whole line), "2 x 400g" is 800 g."""
    assert parse_stated_amount(raw, quantity, None) == expected


@pytest.mark.parametrize(
    ("raw", "quantity", "unit"),
    [
        ("2 tbsp", 2.0, "tbsp"),  # a line with a unit already says how much
        ("4 Chopped", 4.0, None),  # no weight written: nothing to read, nothing to guess
        ("2 (large)", 2.0, None),
        ("1 (3 inch) piece", 1.0, None),  # a length is not a weight
        ("400g", None, None),
        ("", 1.0, None),
    ],
)
def test_no_stated_amount_is_invented(raw: str, quantity: float | None, unit: str | None) -> None:
    assert parse_stated_amount(raw, quantity, unit) is None
