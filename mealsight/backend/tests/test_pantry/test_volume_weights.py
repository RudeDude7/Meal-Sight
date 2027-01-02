"""What a measured volume weighs, from a published chart, and how sure that is."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mealsight.pantry.line_weight import line_weight
from mealsight.pantry.volume_weights import VOLUME_WEIGHTS

_CUP = 236.5882365


def test_every_row_says_where_it_came_from_and_its_grams_are_in_its_own_wording() -> None:
    """The generator reads the grams out of the chart with its wording; the two cannot differ."""
    for key, row in VOLUME_WEIGHTS.items():
        assert row.source.startswith(("King Arthur", "USDA")), key
        assert row.ref and row.wording and row.grams > 0 and row.amount > 0, key
        assert re.search(rf"= {row.grams:g} g$", row.wording), (key, row.wording)
        assert row.unit in {"cup", "tbsp", "tsp", "fl oz"}, key


def test_a_typical_row_that_two_sources_disagree_on_says_so_in_its_note() -> None:
    soda = VOLUME_WEIGHTS["baking soda"]
    assert not soda.exact and "King Arthur" in soda.note and "apart" in soda.note
    assert not VOLUME_WEIGHTS["miniature marshmallow"].exact
    assert VOLUME_WEIGHTS["cocoa"].exact and "Agrees with USDA" in VOLUME_WEIGHTS["cocoa"].note


def test_ghee_is_weighed_from_the_king_arthur_chart() -> None:
    weight = line_weight(1.0, "cup", "ghee", text="Ghee 1 cup")
    assert weight is not None and not weight.typical
    assert weight.grams == pytest.approx(44 * 4, abs=0.5)  # 1/4 cup = 44 g
    assert "King Arthur" in weight.basis


def test_unsalted_butter_is_keyed_like_butter_so_the_chart_row_is_found_under_the_matching_key() -> None:
    from mealsight.pantry.line_weight import _VOLUME_BY_KEY

    assert "butter" in _VOLUME_BY_KEY and "unsalted butter" not in _VOLUME_BY_KEY
    assert line_weight(1.0, "cup", "butter", text="Unsalted Butter 1 cup") is not None


def test_a_millilitre_line_is_weighed_from_a_cup_row() -> None:
    weight = line_weight(100.0, "ml", "creme fraiche", text="Creme Fraiche 100ml")
    assert weight is not None
    assert weight.grams == pytest.approx(113 / (0.5 * _CUP) * 100)


def test_pieces_are_a_typical_weight_and_powders_are_not() -> None:
    chips = line_weight(2.0, "cup", "chocolate chip", text="Chocolate Chips 2 cups")
    cocoa = line_weight(5.0, "tbsp", "cocoa", text="Cocoa 5 tbs")
    assert chips is not None and chips.typical and chips.grams == pytest.approx(340)
    assert cocoa is not None and not cocoa.typical


def test_vanilla_is_weighed_by_the_spoon_and_not_by_the_cup() -> None:
    """The corpus has "Vanilla 1 1/2 cups" (a pudding, not extract): the row is for spoon measures."""
    assert line_weight(1.0, "tsp", "vanilla", text="Vanilla 1 tsp") is not None
    assert line_weight(1.5, "cup", "vanilla", text="Vanilla 1 1/2 cups") is None


def test_ground_ginger_is_the_ground_record_and_a_bare_ginger_stays_the_fresh_one() -> None:
    ground = line_weight(2.0, "tsp", "ginger", text="Ground Ginger 2 tsp")
    fresh = line_weight(2.0, "tsp", "ginger", text="Ginger 2 tsp")
    assert ground is not None and not ground.typical and ground.grams == pytest.approx(2 * 1.8)
    assert fresh is not None and fresh.typical and fresh.grams == pytest.approx(2 * 2.0)


@pytest.mark.parametrize(
    "canonical", ["thyme", "basil", "mint", "dill", "marjoram", "sage", "sea salt", "kosher salt"]
)
def test_ingredients_whose_form_or_grain_is_ambiguous_stay_left_out(canonical: str) -> None:
    """Fresh or dried, fine or flaky salt: the answer changes the weight, so there is no number."""
    assert line_weight(1.0, "tsp", canonical, text=f"{canonical} 1 tsp") is None


_CHART_MEASURE_PHRASES = (
    re.compile(r"\b(?:teaspoons?|tablespoons?)\b", re.IGNORECASE),  # the chart spells its units out
    re.compile(r"\(\s*\d+(?:/\d+)?\s*(?:cups?|tbsp|tsp)\s*\)"),  # its "8 tablespoons (1/2 cup)" equivalents
    re.compile(r"\d+/\d+"),  # its fractions ("1/4 cup"); ours are decimals
)


def test_the_charts_phrasing_does_not_come_back() -> None:
    """GUARD AGAINST THE WORDING RETURNING. It does not check the regeneration: that needs the saved chart
    page, which is not in the repository. What it checks is the committed file: a King Arthur row carries only
    a number, a unit and a citation (its `wording` is exactly "<amount> <unit> = <grams> g"), and neither a
    row's note nor the file's text contains the chart's own phrasing (spelled-out units, bracketed
    equivalents, fractions). A regeneration that brought the cell text back would fail here."""
    plain = re.compile(r"^\d+(?:\.\d+)? (?:cup|tbsp|tsp|fl oz) = \d+(?:\.\d+)? g$")
    for key, row in VOLUME_WEIGHTS.items():
        if row.source.startswith("King Arthur"):
            assert plain.match(row.wording), (key, row.wording)
            assert row.wording == f"{row.amount:g} {row.unit} = {row.grams:g} g", (key, row.wording)
        for pattern in _CHART_MEASURE_PHRASES:
            for text in (row.wording, row.note):
                if row.source.startswith("King Arthur") or "King Arthur" in text:
                    assert not pattern.search(text), (key, pattern.pattern, text)
    source = (Path(__file__).parents[2] / "mealsight" / "pantry" / "volume_weights.py").read_text()
    assert not re.search(r"\(\s*\d+/\d+\s*cups?\s*\)", source), "a bracketed chart equivalent is in the file"


def test_rows_with_the_same_grams_in_usda_come_from_usda() -> None:
    """A public-domain source wins when it gives the identical figure: five rows were moved off the chart."""
    expected = {
        "cheddar cheese": 113.0,
        "monterey jack cheese": 113.0,
        "mexican cheese": 113.0,
        "white chocolate chip": 170.0,
        "chocolate chip": 170.0,
    }
    for key, grams in expected.items():
        row = VOLUME_WEIGHTS[key]
        assert row.source.startswith("USDA") and row.ref.startswith("fdc "), key
        assert row.grams == grams and row.amount == 1.0 and row.unit == "cup", key
