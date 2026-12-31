"""Every unicode vulgar fraction parses as a quantity; the ASCII forms parse as they always did."""

from __future__ import annotations

import pytest

from mealsight.seed.recipe_parsing import _COUNT_MEASURE, _UNICODE_FRACTIONS, parse_measure

_VALUES = {
    "¼": 0.25, "½": 0.5, "¾": 0.75, "⅐": 1 / 7, "⅑": 1 / 9, "⅒": 0.1, "⅓": 1 / 3, "⅔": 2 / 3,
    "⅕": 0.2, "⅖": 0.4, "⅗": 0.6, "⅘": 0.8, "⅙": 1 / 6, "⅚": 5 / 6, "⅛": 0.125, "⅜": 0.375,
    "⅝": 0.625, "⅞": 0.875,
}  # fmt: skip


def test_the_table_and_the_expected_values_cover_the_same_glyphs() -> None:
    assert set(_VALUES) == set(_UNICODE_FRACTIONS)


@pytest.mark.parametrize(("glyph", "value"), list(_VALUES.items()))
def test_a_glyph_alone_and_after_a_whole_number_and_a_hyphen(glyph: str, value: float) -> None:
    assert parse_measure(f"{glyph} cup") == (pytest.approx(value), "cup")
    assert parse_measure(f"1 {glyph} cups") == (pytest.approx(1 + value), "cup")
    assert parse_measure(f"1-{glyph} cups") == (pytest.approx(1 + value), "cup")


@pytest.mark.parametrize(("text", "expected"), [("1/2 cup", (0.5, "cup")), ("1 1/2 cups", (1.5, "cup"))])
def test_the_ascii_forms_parse_as_they_did(text: str, expected: tuple[float, str]) -> None:
    assert parse_measure(text) == expected


@pytest.mark.parametrize("glyph", list(_VALUES))
def test_a_bare_glyph_measure_is_a_count_not_a_unit(glyph: str) -> None:
    assert _COUNT_MEASURE.match(f"1 {glyph}") is not None
