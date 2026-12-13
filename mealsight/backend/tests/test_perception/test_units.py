"""Label text read as a quantity unit: rejected, with the item recorded as one sealed package."""

from __future__ import annotations

import pytest

from mealsight.perception.units import is_label_text, sanitize_quantity_unit


@pytest.mark.parametrize(
    "unit",
    [
        "servings per container",
        "serving",
        "servings",
        "calories",
        "per serving",
        "25% daily value",
        "net wt 12 oz",
        "12 oz",
        "a b c d",
    ],
)
def test_label_text_is_not_a_unit(unit: str) -> None:
    assert is_label_text(unit)


@pytest.mark.parametrize(
    "unit", ["count", "lb", "liter", "jar", "carton", "package", "bottle", "bunch", "loaf", "can", "head of"]
)
def test_real_units_pass(unit: str) -> None:
    assert not is_label_text(unit)
    assert sanitize_quantity_unit(2.0, unit) == (2.0, unit)


def test_the_nutrition_panel_reading_becomes_one_package() -> None:
    assert sanitize_quantity_unit(17.0, "servings per container") == (1.0, "package")


def test_no_unit_is_left_alone() -> None:
    assert sanitize_quantity_unit(None, None) == (None, None)
    assert sanitize_quantity_unit(3.0, None) == (3.0, None)
