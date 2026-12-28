"""Which rows need a container size, and how much each matters."""

from __future__ import annotations

from typing import Any

from mealsight.pantry.size_needs import sizes_needed


def _canon(name: str) -> str:
    return name.strip().lower()


def _row(id_: int, name: str, quantity: float | None, unit: str | None, **extra: Any) -> dict[str, Any]:
    return {"id": id_, "name": name, "quantity": quantity, "unit": unit, "package_amount": None, **extra}


def _line(name: str, quantity: float | None, unit: str | None, **extra: Any) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "unit": unit, **extra}


def test_rows_are_listed_by_how_many_recipes_would_use_them() -> None:
    rows = [_row(1, "sugar", 1.0, "bag"), _row(2, "butter", 1.0, "container")]
    recipes = [
        [_line("Sugar", 1.0, "cup"), _line("Butter", 2.0, "tbsp")],
        [_line("Butter", 1.0, "cup")],
        [_line("Butter", 3.0, "tbsp"), _line("Butter", 1.0, "cup")],  # two lines, one recipe
    ]
    needs = sizes_needed(rows, recipes, _canon)
    assert [(n.name, n.recipes_affected) for n in needs] == [("butter", 3), ("sugar", 1)]
    assert needs[0].size_units == ["g", "ml"] and needs[0].size_unit == "g"


def test_a_row_counted_one_by_one_is_never_asked_for_a_size() -> None:
    rows = [_row(1, "tomato", 6.0, "count"), _row(2, "garlic", 3.0, "clove"), _row(3, "egg", 10.0, None)]
    recipes = [[_line("Tomato", 1.0, "cup"), _line("Garlic", 2.0, "tbsp"), _line("Egg", 1.0, "cup")]]
    assert sizes_needed(rows, recipes, _canon) == []


def test_a_can_is_a_container_and_is_asked() -> None:
    rows = [_row(1, "tomato puree", 2.0, "can")]
    assert [n.name for n in sizes_needed(rows, [[_line("Tomato Puree", 2.0, "tbsp")]], _canon)] == [
        "tomato puree"
    ]


def test_a_row_that_already_has_a_size_or_no_recipe_would_draw_from_is_left_out() -> None:
    rows = [_row(1, "sugar", 1.0, "bag", package_amount=1000.0), _row(2, "saffron", 1.0, "jar")]
    recipes = [[_line("Sugar", 1.0, "cup"), _line("Paprika", 1.0, "tsp")]]  # no recipe uses the saffron
    assert sizes_needed(rows, recipes, _canon) == []


def test_a_line_the_row_can_already_be_subtracted_from_does_not_count() -> None:
    """ "2 jars" against a row of jars is a plain subtraction: no size is needed for that line."""
    rows = [_row(1, "peanut butter", 3.0, "jar")]
    assert sizes_needed(rows, [[_line("Peanut Butter", 1.0, "jar")]], _canon) == []


def test_a_line_with_no_amount_and_a_row_with_no_quantity_are_not_counted() -> None:
    rows = [_row(1, "sugar", None, "bag"), _row(2, "butter", 1.0, "container")]
    recipes = [[_line("Sugar", 1.0, "cup"), _line("Butter", None, "tbsp")]]
    assert sizes_needed(rows, recipes, _canon) == []
