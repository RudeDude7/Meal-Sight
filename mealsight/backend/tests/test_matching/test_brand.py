"""Stripping a trailing brand or descriptor vision fused onto a food name; real food words stay."""

from __future__ import annotations

import pytest

from mealsight.matching.brand import food_words, strip_brand_suffix

KNOWN = {
    "milk", "yogurt", "ketchup", "mayonnaise", "sugar", "peanut butter", "almond butter", "coconut milk",
    "sweet potato", "potato", "butter", "cream cheese", "cheese", "cream", "corn", "pickle",
}  # fmt: skip
VOCAB = food_words(KNOWN)


def strip(name: str) -> str:
    return strip_brand_suffix(name, lambda w: w in KNOWN, VOCAB)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ketchup heinz", "ketchup"),
        ("mayonnaise hellmann s", "mayonnaise"),
        ("milk land o lake", "milk"),
        ("milk a2 protein", "milk"),
        ("yogurt dannon activia", "yogurt"),
        ("yogurt blue lid", "yogurt"),
        ("sugar granulated", "sugar"),
        ("peanut butter jif", "peanut butter"),
    ],
)
def test_a_trailing_brand_or_descriptor_is_removed(raw: str, expected: str) -> None:
    assert strip(raw) == expected


@pytest.mark.parametrize(
    "name", ["sweet potato", "almond butter", "coconut milk", "cream cheese", "peanut butter", "dill pickle"]
)
def test_real_food_words_are_never_stripped(name: str) -> None:
    assert strip(name) == name


def test_a_name_whose_leading_words_are_unknown_is_left_alone() -> None:
    assert strip("biena roasted edamame") == "biena roasted edamame"
    assert strip("mixed berry") == "mixed berry"
