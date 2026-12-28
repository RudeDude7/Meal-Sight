"""When a recipe quantity may be subtracted from a pantry quantity."""

from __future__ import annotations

import pytest

from mealsight.pantry.unit_compat import units_comparable


@pytest.mark.parametrize(
    ("recipe", "pantry"),
    [
        (None, None),  # 3 eggs against 10 eggs
        (None, "count"),
        ("piece", None),
        ("cup", "cup"),
        ("cups", "cup"),
        ("Clove", "cloves"),
        ("g", "G"),
        ("tin", "can"),  # a tin is a can
        ("tins", "tin"),
        ("can", "cans"),
    ],
)
def test_same_thing_counted_is_comparable(recipe: str | None, pantry: str | None) -> None:
    assert units_comparable(recipe, pantry) is True


@pytest.mark.parametrize(
    ("recipe", "pantry"),
    [
        ("cup", "jar"),  # the reported case: peanut butter
        ("cup", None),
        (None, "jar"),
        ("g", "ml"),
        ("tbsp", "cup"),  # no conversion table, so not comparable
        ("clove", "head"),
        ("tin", None),  # one tin of tomatoes is not "one" of something counted
        ("tin", "jar"),
    ],
)
def test_different_things_counted_are_not_comparable(recipe: str | None, pantry: str | None) -> None:
    assert units_comparable(recipe, pantry) is False
