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
