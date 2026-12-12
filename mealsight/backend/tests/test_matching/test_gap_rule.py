"""The size-scaled gap rule. Cookable needs a score of 0.5 or more, nothing critical missing, and no more than
a third of the recipe's critical-and-important lines missing (rounded down, minimum 1). Optional lines count
toward neither side."""

from __future__ import annotations

import pytest

from mealsight.matching.matcher import RecipeIngredientInput, match_recipe, missing_allowance

_NO_SUBS: dict[str, list] = {}  # type: ignore[type-arg]


def _recipe(have: int, missing: int, optional_missing: int = 0, importance: str = "important"):  # type: ignore[no-untyped-def]
    lines = [RecipeIngredientInput(name=f"have{i}", importance=importance) for i in range(have)]  # type: ignore[arg-type]
    lines += [RecipeIngredientInput(name=f"lack{i}", importance=importance) for i in range(missing)]  # type: ignore[arg-type]
    lines += [RecipeIngredientInput(name=f"opt{i}", importance="optional") for i in range(optional_missing)]
    return lines, [f"have{i}" for i in range(have)]


@pytest.mark.parametrize(
    ("required_lines", "allowed"),
    [(0, 1), (1, 1), (3, 1), (5, 1), (6, 2), (8, 2), (9, 3), (13, 4), (16, 5)],
)
def test_the_allowance_is_a_third_rounded_down_with_a_minimum_of_one(
    required_lines: int, allowed: int
) -> None:
    assert missing_allowance(required_lines) == allowed


def test_a_flat_cap_would_treat_these_two_dishes_alike_the_share_does_not() -> None:
    # Two missing lines: fine in a 16-line stew, not in a 6-line dish where that is a third plus.
    stew_lines, stew_pantry = _recipe(have=14, missing=2)
    small_lines, small_pantry = _recipe(have=4, missing=2)
    assert match_recipe(stew_lines, stew_pantry, _NO_SUBS, {}).can_cook is True
    assert match_recipe(small_lines, small_pantry, _NO_SUBS, {}).can_cook is True  # 2 of 6 = a third: allowed
    tiny_lines, tiny_pantry = _recipe(have=3, missing=2)  # 2 of 5: allowance 1
    result = match_recipe(tiny_lines, tiny_pantry, _NO_SUBS, {})
    assert result.match_score >= 0.5 and result.can_cook is False


def test_the_tortilla_shape_is_blocked_with_a_reason() -> None:
    # 8 required lines, 3 missing: score 0.625 passes the old bar, the allowance is 2.
    lines, pantry = _recipe(have=5, missing=3)
    result = match_recipe(lines, pantry, _NO_SUBS, {})
    assert result.match_score == 0.625
    assert result.can_cook is False
    assert "too many essential ingredients missing (3 of 8; at most 2 allowed)" in result.summary


def test_a_dish_missing_one_staple_is_still_cookable() -> None:
    lines, pantry = _recipe(have=4, missing=1)
    assert match_recipe(lines, pantry, _NO_SUBS, {}).can_cook is True


def test_a_big_recipe_may_miss_more_in_absolute_terms() -> None:
    ok_lines, ok_pantry = _recipe(have=11, missing=5)  # 5 of 16 allowed
    over_lines, over_pantry = _recipe(have=10, missing=6)
    assert match_recipe(ok_lines, ok_pantry, _NO_SUBS, {}).can_cook is True
    assert match_recipe(over_lines, over_pantry, _NO_SUBS, {}).can_cook is False


def test_optional_lines_count_toward_neither_side() -> None:
    # 6 required with 2 missing is allowed (a third); two missing optional lines do not tip it over.
    lines, pantry = _recipe(have=4, missing=2, optional_missing=2)
    result = match_recipe(lines, pantry, _NO_SUBS, {})
    assert result.match_score == 0.5 and result.can_cook is True


def test_a_critical_gap_still_blocks_whatever_the_share() -> None:
    lines = [RecipeIngredientInput(name="egg", importance="critical")] + [
        RecipeIngredientInput(name=f"have{i}", importance="important") for i in range(9)
    ]
    result = match_recipe(lines, [f"have{i}" for i in range(9)], _NO_SUBS, {})
    assert result.can_cook is False and result.critical_missing == ["egg"]
