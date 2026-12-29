"""One table decides what a unit word is: plurals, spellings and folds are resolved in mealsight.units."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mealsight.pantry.unit_compat import units_comparable
from mealsight.units import canonical_unit, comparison_unit

WORDS = json.loads((Path(__file__).parents[2] / "test_data" / "unit_words.json").read_text())


@pytest.mark.parametrize(("a", "b"), WORDS["pairs"])
def test_spelled_out_and_plural_forms_compare_equal_in_both_directions(a: str, b: str) -> None:
    assert comparison_unit(a) == comparison_unit(b)
    assert units_comparable(a, b) and units_comparable(b, a)


@pytest.mark.parametrize("word", WORDS["intact"])
def test_words_that_really_end_in_s_survive_intact(word: str) -> None:
    assert canonical_unit(word) == word


@pytest.mark.parametrize(("a", "b"), WORDS["different"])
def test_a_genuine_mismatch_is_still_reported(a: str, b: str) -> None:
    assert not units_comparable(a, b) and not units_comparable(b, a)


def test_canonical_unit_never_returns_none_and_trims() -> None:
    assert canonical_unit(None) == "" and canonical_unit("  Tbsp. ") == "tbsp"
