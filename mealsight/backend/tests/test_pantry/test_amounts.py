"""Units, conversion and the container-count rule for packaged items."""

from __future__ import annotations

import pytest

from mealsight.pantry.amounts import (
    container_count,
    convert_to_package_unit,
    fullness,
    to_package_amount,
    unit_kind,
)
from mealsight.pantry.density import DENSITY_G_PER_ML, density_g_per_ml

PEANUT_BUTTER = DENSITY_G_PER_ML["peanut butter"]


def test_unit_kinds() -> None:
    assert [unit_kind(u) for u in ("g", "kg", "oz", "lb", "cups", "tbsp", "ml", "fl oz")] == [
        "mass",
        "mass",
        "mass",
        "mass",
        "volume",
        "volume",
        "volume",
        "volume",
    ]
    assert [unit_kind(u) for u in (None, "", "clove", "pinch", "jar", "can")] == [None] * 6


def test_a_typed_amount_is_stored_in_grams_or_millilitres() -> None:
    assert to_package_amount(1, "lb") == (pytest.approx(453.59237), "g")
    assert to_package_amount(16, "oz") == (pytest.approx(453.59237), "g")
    assert to_package_amount(2, "l") == (2000.0, "ml")
    assert to_package_amount(1, "jar") is None


def test_half_a_cup_of_peanut_butter_is_the_reported_129_grams() -> None:
    grams = convert_to_package_unit(0.5, "cup", "g", lambda: PEANUT_BUTTER)
    assert grams == pytest.approx(129.0, abs=0.01)  # 258 g per cup, the figure from the brief


def test_same_kind_needs_no_density() -> None:
    def no_density() -> float | None:
        raise AssertionError("density must not be asked for")

    assert convert_to_package_unit(2, "tbsp", "ml", no_density) == pytest.approx(29.57, abs=0.01)
    assert convert_to_package_unit(0.5, "kg", "g", no_density) == 500.0


def test_a_missing_density_means_cannot_convert_not_a_guess() -> None:
    assert convert_to_package_unit(1, "cup", "g", lambda: None) is None
    assert convert_to_package_unit(100, "g", "ml", lambda: None) is None


def test_other_units_never_convert() -> None:
    assert convert_to_package_unit(2, "clove", "g", lambda: 1.0) is None
    assert convert_to_package_unit(1, None, "g", lambda: 1.0) is None


def test_grams_convert_to_millilitres_through_density() -> None:
    assert convert_to_package_unit(240, "g", "ml", lambda: 1.2) == pytest.approx(200.0)


@pytest.mark.parametrize(
    ("remaining", "size", "expected"),
    [
        (450, 450, 1),
        (449.9, 450, 1),
        (322, 450, 1),
        (900, 450, 2),
        (772, 450, 2),
        (450.1, 450, 2),
        (0, 450, 0),
    ],
)
def test_container_count_only_drops_when_a_containers_worth_is_gone(
    remaining: float, size: float, expected: int
) -> None:
    assert container_count(remaining, size) == expected


def test_fullness_is_remaining_over_the_containers_on_hand() -> None:
    assert fullness(322, 450, 1) == pytest.approx(322 / 450)
    assert fullness(772, 450, 2) == pytest.approx(772 / 900)
    assert fullness(None, None, 1) is None
    assert fullness(450, 450, 1) == 1.0


def test_density_lookup_follows_synonyms() -> None:
    assert density_g_per_ml("Flour", {"flour": "all purpose flour"}) == DENSITY_G_PER_ML["all purpose flour"]
    assert density_g_per_ml("Mystery Paste", {}) is None
