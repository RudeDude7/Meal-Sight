"""How a pantry quantity reads beside its unit: one plural rule, the one in quantity_display."""

from __future__ import annotations

import pytest

from mealsight.pantry.quantity_display import quantity_label, unit_label


@pytest.mark.parametrize(
    ("quantity", "unit", "expected"),
    [
        (1, "bunches", "1 bunch"),
        (2, "bunches", "2 bunches"),
        (1, "bunch", "1 bunch"),
        (2, "bunch", "2 bunches"),
        (1, "loaves", "1 loaf"),
        (2, "loaf", "2 loaves"),
        (1, "glasses", "1 glass"),
        (2, "glass", "2 glasses"),
        (1, "boxes", "1 box"),
        (2, "box", "2 boxes"),
        (2, "pinch", "2 pinches"),
        (1, "tins", "1 tin"),
        (3, "slice", "3 slices"),
        (0.5, "cup", "0.5 cup"),
        (1.5, "bunch", "1.5 bunches"),
        (1, "jar", "1 jar"),
        (2, "jar", "2 jars"),
    ],
)
def test_a_word_reads_singular_at_one_or_less_and_plural_above_however_it_was_stored(
    quantity: float, unit: str, expected: str
) -> None:
    assert quantity_label(quantity, unit) == expected


@pytest.mark.parametrize("word", ["cress", "citrus", "hummus", "asparagus", "molasses", "swiss"])
def test_words_that_really_end_in_s_are_not_mangled(word: str) -> None:
    assert unit_label(word, 1) == word


@pytest.mark.parametrize(
    ("quantity", "unit", "expected"),
    [
        (500, "g", "500 g"),
        (1.5, "kg", "1.5 kg"),
        (2, "tbsp", "2 tbsp"),
        (2, "fl oz", "2 fl oz"),
        (5, "count", "5 count"),
    ],
)
def test_measures_and_plain_counts_never_change(quantity: float, unit: str, expected: str) -> None:
    assert quantity_label(quantity, unit) == expected


def test_a_count_reads_in_eighths_and_an_unknown_quantity_has_no_text() -> None:
    assert quantity_label(4.75, "clove") == "4 3/4 cloves"
    assert quantity_label(3, None) == "3"
    assert quantity_label(None, "bunch") is None
