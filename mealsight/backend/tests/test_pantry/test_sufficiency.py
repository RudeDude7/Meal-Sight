"""Is there enough of what the pantry has? The pure check, line by line."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.pantry.deduction import scale_factor, scaled_quantity
from mealsight.pantry.sufficiency import check_sufficiency


def line(
    name: str, quantity: float | None, unit: str | None = None, importance: str = "important"
) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "unit": unit, "importance": importance}


def matched(*names: str, **recipe_names: str) -> list[dict[str, Any]]:
    return [{"name": n, "recipe_name": recipe_names.get(n.replace(" ", "_"))} for n in names]


def row(name: str, quantity: float | None, unit: str | None = None, **tracked: Any) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "unit": unit, **tracked}


def check(
    lines: list[dict[str, Any]],
    names: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    servings: int = 4,
    base: int | None = 4,
):
    return check_sufficiency(lines, names, rows, servings=servings, servings_base=base)


def test_one_egg_for_a_recipe_that_calls_for_three_is_short_and_says_so() -> None:
    result = check([line("Eggs", 3)], matched("egg", egg="Eggs"), [row("egg", 1)])

    assert [s.note for s in result.short] == ["Eggs: have 1 of 3"]
    assert (result.checked_count, result.not_checked_count) == (1, 0)
    assert result.short[0].importance == "important"


def test_enough_is_sufficient_and_listed_nowhere() -> None:
    result = check([line("Eggs", 3)], matched("egg", egg="Eggs"), [row("egg", 12)])

    assert result.short == [] and result.checked_count == 1


def test_the_quantities_are_scaled_by_servings_over_the_recipes_base() -> None:
    # base 4, cooking 2: half of 3 tomatoes is exactly 1 1/2 (divisible), as the cook deducts it
    short = check([line("Tomatoes", 3)], matched("tomato", tomato="Tomatoes"), [row("tomato", 1)], servings=2)
    enough = check(
        [line("Tomatoes", 3)], matched("tomato", tomato="Tomatoes"), [row("tomato", 1.5)], servings=2
    )

    assert [s.note for s in short.short] == ["Tomatoes: have 1 of 1 1/2"]
    assert enough.short == []


def test_half_a_tomato_is_half_a_tomato_as_the_cook_deducts_it() -> None:
    names = matched("tomato", tomato="Tomato")
    fine = check([line("Tomato", 1)], names, [row("tomato", 0.5)], servings=2)  # needs 0.5
    short = check([line("Tomato", 1)], names, [row("tomato", 0.25)], servings=2)

    assert fine.short == [] and fine.checked_count == 1
    assert [s.note for s in short.short] == ["Tomato: have 1/4 of 1/2"]  # in eighths, like the recipe


def test_half_an_egg_needs_a_whole_one_and_the_check_says_so_as_the_cook_will() -> None:
    names = matched("egg", egg="Eggs")
    short = check([line("Eggs", 1)], names, [row("egg", 0)], servings=2)  # the recipe says 1/2
    enough = check([line("Eggs", 1)], names, [row("egg", 1)], servings=2)

    assert enough.short == []
    assert [s.note for s in short.short] == ["Eggs: have 0 of 1, the recipe needs 1/2 and it is not split"]
    assert short.short[0].need == 1.0 and short.short[0].exact_need == 0.5


def test_a_jar_with_no_amount_cannot_be_checked_and_says_why() -> None:
    result = check(
        [line("Peanut Butter", 1, "cup")],
        matched("peanut butter", peanut_butter="Peanut Butter"),
        [row("peanut butter", 2, "jar")],
    )

    assert result.short == []
    assert (result.checked_count, result.not_checked_count) == (0, 1)
    assert "2 jar" in (result.not_checked[0].note or "") and "no amount entered" in (
        result.not_checked[0].note or ""
    )


def test_a_packaged_item_with_an_amount_is_checked_in_grams() -> None:
    tracked = row("peanut butter", 1, "jar", package_amount=450.0, package_unit="g", remaining_amount=100.0)

    result = check(
        [line("Peanut Butter", 1, "cup")], matched("peanut butter", peanut_butter="Peanut Butter"), [tracked]
    )

    assert [s.note for s in result.short] == ["Peanut Butter: have 100 g of 258 g"]  # 1 cup = 258 g
    assert (result.short[0].need, result.short[0].have, result.short[0].unit) == (258.0, 100.0, "g")


def test_a_packaged_item_with_enough_left_is_sufficient() -> None:
    tracked = row("peanut butter", 1, "jar", package_amount=450.0, package_unit="g", remaining_amount=300.0)

    result = check(
        [line("Peanut Butter", 1, "cup")], matched("peanut butter", peanut_butter="Peanut Butter"), [tracked]
    )

    assert result.short == [] and result.checked_count == 1


def test_an_amount_that_cannot_be_converted_is_not_checked_not_guessed() -> None:
    tracked = row("mystery paste", 1, "jar", package_amount=450.0, package_unit="g", remaining_amount=10.0)

    result = check(
        [line("Mystery Paste", 1, "cup")], matched("mystery paste", mystery_paste="Mystery Paste"), [tracked]
    )

    assert result.short == [] and result.not_checked_count == 1


def test_a_recipe_that_gives_no_amount_is_not_checked() -> None:
    result = check([line("Salt", None, "tsp")], matched("salt", salt="Salt"), [row("salt", 1, "container")])

    assert result.not_checked[0].note == "the recipe gives no amount"


def test_a_pantry_row_with_no_quantity_is_not_checked() -> None:
    result = check([line("Lettuce", 1)], matched("lettuce", lettuce="Lettuce"), [row("lettuce", None)])

    assert result.not_checked[0].note == "no quantity is recorded in the pantry"


def test_the_same_unit_is_compared_directly() -> None:
    short = check([line("Milk", 2, "cup")], matched("milk", milk="Milk"), [row("milk", 1, "cup")], servings=4)
    enough = check(
        [line("Milk", 2, "cup")], matched("milk", milk="Milk"), [row("milk", 3, "cup")], servings=4
    )

    assert [s.note for s in short.short] == ["Milk: have 1 cup of 2 cup"]
    assert enough.short == []


def test_a_line_found_by_its_recipe_spelling_when_the_canonical_name_differs() -> None:
    result = check(
        [line("Flour", 3, "cup")],
        [{"name": "all purpose flour", "recipe_name": "Flour"}],
        [row("all purpose flour", 1, "cup")],
    )

    assert [s.note for s in result.short] == ["Flour: have 1 cup of 3 cup"]


def test_a_more_specific_pantry_item_is_the_row_that_is_checked() -> None:
    result = check(
        [line("Chicken", 4)], [{"name": "chicken", "recipe_name": "Chicken"}], [row("chicken thigh", 2)]
    )

    assert [s.note for s in result.short] == ["Chicken: have 2 of 4"]


def test_a_matched_line_with_no_pantry_row_is_not_counted_at_all() -> None:
    """A ticked, hypothetical ingredient 'matches' but is not in the pantry: nothing to check or claim."""
    result = check([line("Eggs", 3)], matched("egg", egg="Eggs"), [])

    assert (result.checked_count, result.not_checked_count, result.short) == (0, 0, [])


def test_counts_cover_every_line_the_pantry_matched() -> None:
    lines = [
        line("Eggs", 3),
        line("Salt", None, "tsp"),
        line("Peanut Butter", 1, "cup"),
        line("Milk", 1, "cup"),
    ]
    names = matched(
        "egg",
        "salt",
        "peanut butter",
        "milk",
        egg="Eggs",
        salt="Salt",
        peanut_butter="Peanut Butter",
        milk="Milk",
    )
    rows = [row("egg", 1), row("salt", 1, "container"), row("peanut butter", 1, "jar"), row("milk", 5, "cup")]

    result = check(lines, names, rows)

    assert (result.checked_count, result.not_checked_count, len(result.short)) == (2, 2, 1)


@pytest.mark.parametrize(
    ("servings", "base", "expected"), [(2, 4, 0.5), (4, 4, 1.0), (8, 4, 2.0), (3, None, 1.0), (3, 0, 1.0)]
)
def test_the_scale_factor_is_the_deductions(servings: int, base: int | None, expected: float) -> None:
    assert scale_factor(servings, base) == expected


def test_scaled_quantities_are_rounded_the_way_the_deduction_rounds_them() -> None:
    assert scaled_quantity(1.0, 1 / 3) == 0.3333
