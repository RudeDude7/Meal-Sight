"""How a grocery line's quantities are worded. The totals themselves are tested with the aggregation."""

from __future__ import annotations

import pytest

from mealsight.pantry.quantity_display import describe_quantities


@pytest.mark.parametrize(
    ("name", "quantities", "expected"),
    [
        # A count is a count of the thing.
        ("potato", [(2, None)], "2 potatoes"),
        ("egg", [(1, None)], "1 egg"),
        ("cherry", [(12, "")], "12 cherries"),
        ("tomato", [(3, None)], "3 tomatoes"),
        ("garlic", [(4, None)], "4 garlic"),
        # One measure: one unit, number first.
        ("butter", [(200, "g"), (12, "g")], "212 g butter"),
        ("rice", [(1, "kg"), (500, "g")], "1.5 kg rice"),
        ("flour", [(2, "lb")], "2 lb flour"),
        ("sugar", [(1, "cup")], "1 cup sugar"),
        ("sugar", [(2, "cup")], "2 cups sugar"),
        ("garlic", [(3, "clove")], "3 cloves garlic"),
        # Mass and volume with a density: one weight, the volume kept in brackets.
        ("butter", [(1, "cup"), (12.5, "g")], "240 g butter (about 1 cup)"),
        ("milk", [(2, "tbsp"), (175, "g")], "206 g milk (about 3/4 cup)"),
        ("sugar", [(0.5, "cup")], "0.5 cup sugar"),
        ("chicken breast", [(0.75, "kg")], "0.75 kg chicken breast"),
        # No density for it, so the two measures stay apart, in lower case.
        ("potato", [(1, "cup"), (200, "g")], "potato - 200 g plus 1 cup"),
        # A count cannot be turned into grams (no weight-per-item table), so it is not.
        ("potato", [(2, None), (200, "g")], "2 potatoes plus 200 g"),
        ("garlic", [(2, "clove"), (1, "head")], "garlic - 2 cloves plus 1 head"),
        # No stated amount: the name stands alone.
        ("flour", [(None, None)], None),
    ],
)
def test_each_form(
    name: str, quantities: list[tuple[float | None, str | None]], expected: str | None
) -> None:
    assert describe_quantities(name, quantities, {}) == expected


def test_no_unit_is_ever_capitalised() -> None:
    text = describe_quantities("potato", [(1, "Cup"), (200, "G")], {})
    assert text is not None and "Cup" not in text and " G" not in text


# ---- a shopping line is a whole number of things; the amount reads apart from the name ----


from mealsight.pantry.quantity_display import describe_amount  # noqa: E402


def test_a_fraction_of_a_countable_item_rounds_up_to_a_whole_one() -> None:
    assert describe_quantities("carrot", [(0.25, None)], {}) == "1 carrot"
    assert describe_quantities("onion", [(1.25, None)], {}) == "2 onions"
    assert describe_quantities("egg", [(2.5, "count")], {}) == "3 eggs"
    assert describe_quantities("garlic", [(1.5, "clove")], {}) == "2 cloves garlic"


def test_the_total_rounds_not_each_recipe_so_two_small_amounts_are_one_carrot() -> None:
    assert describe_quantities("carrot", [(0.1, None), (0.2, None)], {}) == "1 carrot"


def test_weights_and_volumes_are_left_exactly_as_they_are() -> None:
    assert describe_quantities("cacao", [(0.75, "tbsp")], {}) == "0.75 tbsp cacao"
    assert describe_quantities("mozzarella", [(18, "g")], {}) == "18 g mozzarella"
    assert describe_quantities("saffron", [(0.5, "pinch")], {}) == "0.5 pinch saffron"


def test_a_line_the_user_typed_is_shown_as_typed() -> None:
    assert describe_quantities("egg", [(2.5, None)], {}, round_counts=False) == "2.5 eggs"
    assert describe_amount("egg", [(2.5, None)], {}, round_counts=False) == "2.5"


def test_the_amount_reads_without_the_name() -> None:
    assert describe_amount("avocado", [(5, "units")], {}) == "5 units"
    assert describe_amount("potato", [(2, None)], {}) == "2"
    assert describe_amount("butter", [(1, "cup"), (200, "g")], {}) == "427 g (about 2 cups)"
    assert describe_amount("potato", [(2, None), (200, "g")], {}) == "2 potatoes plus 200 g"
    assert describe_amount("saffron", [(None, None)], {}) is None


@pytest.mark.parametrize(
    ("pair", "name", "quantities", "amount"),
    [
        ("g and kg", "potato", [(100, "g"), (0.375, "kg")], "475 g"),
        ("ml and l", "milk", [(250, "ml"), (0.5, "l")], "750 ml"),
        ("tsp and tbsp", "cacao", [(2, "tsp"), (1, "tbsp")], "25 ml"),
        ("oz and lb", "beef", [(8, "oz"), (1, "lb")], "680 g"),
        ("g and oz", "beef", [(100, "g"), (2, "oz")], "157 g"),
        ("cup and tbsp", "milk", [(1, "cup"), (2, "tbsp")], "266 ml"),
        ("cup and ml", "milk", [(1, "cup"), (100, "ml")], "337 ml"),
    ],
)
def test_two_amounts_of_the_same_dimension_combine_into_one(
    pair: str, name: str, quantities: list[tuple[float, str]], amount: str
) -> None:
    assert describe_amount(name, quantities, {}) == amount, pair
    assert "plus" not in (describe_quantities(name, quantities, {}) or ""), pair


def test_only_amounts_that_cannot_be_added_stay_as_x_plus_y() -> None:
    # a weight and a volume with no density between them, and a count beside a weight
    assert describe_amount("lentil", [(100, "g"), (1, "cup")], {}) == "100 g plus 1 cup"
    assert describe_amount("potato", [(2, None), (200, "g")], {}) == "2 potatoes plus 200 g"


@pytest.mark.parametrize(
    ("name", "quantities", "amount"),
    [
        ("butter", [(1.5, None), (6.25, "g")], "2 butters plus 6.25 g"),
        ("yeast", [(0.5, None), (3.75, "g")], "1 yeast plus 3.75 g"),
        ("potato", [(2, None), (0.5, "kg")], "2 potatoes plus 0.5 kg"),
        ("milk", [(1, None), (250, "ml")], "1 milk plus 250 ml"),
        ("milk", [(1, None), (0.5, "l")], "1 milk plus 0.5 l"),
        ("cacao", [(2, None), (1, "tbsp")], "2 cacaos plus 1 tbsp"),
        ("cacao", [(2, None), (1, "tsp")], "2 cacaos plus 1 tsp"),
        ("flour", [(1, None), (1, "cup")], "1 flour plus 1 cup"),
        ("beef", [(1, None), (2, "oz")], "1 beef plus 2 oz"),
        ("beef", [(1, None), (1, "lb")], "1 beef plus 1 lb"),
        ("garlic", [(1, None), (2, "clove")], "1 garlic plus 2 cloves"),
        ("saffron", [(1, None), (1, "pinch")], "1 saffron plus 1 pinch"),
        ("parsley", [(1, None), (1, "handful")], "1 parsley plus 1 handful"),
    ],
)
def test_a_count_beside_a_measure_keeps_its_noun_in_the_amount_as_it_does_in_the_line(
    name: str, quantities: list[tuple[float, str | None]], amount: str
) -> None:
    assert describe_amount(name, quantities, {}) == amount
    assert describe_quantities(name, quantities, {}) == amount  # one wording for both


def test_a_count_alone_is_still_a_bare_number_beside_its_name() -> None:
    assert describe_amount("onion", [(1, None)], {}) == "1"
    assert describe_amount("egg", [(2, None), (1, "count")], {}) == "3"
