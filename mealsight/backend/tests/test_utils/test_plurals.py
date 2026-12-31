"""The one count-beside-a-noun rule, over the vectors the web app's mirror (src/lib/plurals.ts) also reads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mealsight.utils.plurals import count_noun, name_label, unit_label

VECTORS = json.loads((Path(__file__).parents[3] / "test_data" / "plural_vectors.json").read_text())


@pytest.mark.parametrize(("name", "quantity", "expected"), VECTORS["name_label"])
def test_a_counted_name_agrees_with_its_count(name: str, quantity: float, expected: str) -> None:
    assert name_label(name, quantity) == expected


@pytest.mark.parametrize(("count", "noun", "expected"), VECTORS["count_noun"])
def test_a_count_and_its_noun_agree(count: float, noun: str, expected: str) -> None:
    assert count_noun(count, noun) == expected


@pytest.mark.parametrize(("unit", "quantity", "expected"), VECTORS["unit_label"])
def test_a_unit_agrees_with_its_quantity_however_it_was_stored(
    unit: str, quantity: float, expected: str
) -> None:
    assert unit_label(unit, quantity) == expected


def test_no_user_facing_text_still_hedges_a_count_with_a_bracketed_plural() -> None:
    import re

    root = Path(__file__).parents[2] / "mealsight"
    offenders = []
    for path in root.rglob("*.py"):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            code = line.split("#", 1)[0]
            if re.search(r"\{[^{}]+\} [\w -]*\((?:s|es)\)", code):
                offenders.append(f"{path.relative_to(root)}:{number}")
    assert offenders == []
