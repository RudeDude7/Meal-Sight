"""The evaluation's own food and protein rules (eval/ownrules.py): what they mean, and that they do not move
when the system's rules are broken (a scorer that shared the system's code would move with it)."""

from __future__ import annotations

import pytest

from eval import ownrules
from eval.analysis import Candidate, uses_item
from eval.cases5 import Aspect
from eval.dimension5 import in_aligned_set
from mealsight.matching import normalize, protein


@pytest.mark.parametrize(
    ("lines", "item", "expected"),
    [
        (["Tomatoes", "Onion"], "tomato", True),
        (["Diced Onions"], "onion", True),
        (["Chicken Thighs"], "chicken", True),  # a finer line still uses the item
        (["Chicken"], "chicken thighs", True),  # and the item may be the finer one
        (["Spring Onions"], "scallion", True),
        (["Salted Butter"], "butter", True),
        (["Smoked Salmon"], "salmon", False),  # ready-to-eat, not salmon to cook (could go either way)
        (["Cream Cheese"], "cream", False),  # a different food that shares a word
        (["Sour Cream"], "cream", False),
        (["Green Onions"], "onion", False),
        (["Chicken Stock"], "chicken", False),
        (["Peanut Butter"], "butter", False),
        (["Coconut Milk", "Almond Milk"], "milk", False),
        (["Condensed Milk"], "milk", False),
        (["Black Pepper"], "pepper", False),
        (["Potato Starch"], "potato", False),
    ],
)
def test_what_uses_the_expiring_item_means(lines: list[str], item: str, expected: bool) -> None:
    assert uses_item(lines, item) is expected


def test_the_check_does_not_move_when_the_systems_normalizer_and_synonyms_are_broken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corrupt what the system calls the same food: the scorer's answer must stay what the intent says."""
    monkeypatch.setattr(normalize, "normalize_ingredient", lambda name: "everything")
    assert uses_item(["Tomatoes"], "tomato") is True
    assert uses_item(["Beef"], "milk") is False  # a broken system rule would call these the same food


@pytest.mark.parametrize(
    ("names", "preference", "expected"),
    [
        (["Chicken Breast", "Rice"], "chicken", True),
        (["Chicken Stock", "Rice"], "chicken", False),  # a stock is not the protein
        (["Smoked Salmon"], "salmon", True),
        (["Pilchards"], "fish", True),
        (["Prawns"], "seafood", True),
        (["Beef", "Rice"], "chicken", False),
        (["Lentils"], "chicken or beef", False),
        (["Beef Mince"], "chicken or beef", True),
    ],
)
def test_what_has_the_protein_means(names: list[str], preference: str, expected: bool) -> None:
    assert ownrules.has_protein(names, preference) is expected


def _candidate(names: list[str]) -> Candidate:
    return Candidate("r", "R", None, None, names, 0.5, True, [])


def test_the_protein_check_does_not_move_when_the_systems_protein_function_is_broken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(protein, "names_include_protein", lambda names, preference: True)
    monkeypatch.setattr(protein, "PROTEIN_GROUPS", {})
    assert not in_aligned_set(Aspect("protein", "chicken"), _candidate(["Beef", "Rice"]))
    assert in_aligned_set(Aspect("protein", "chicken"), _candidate(["Chicken", "Rice"]))
    assert in_aligned_set(Aspect("repeat_protein", "chicken"), _candidate(["Beef", "Rice"]))
    assert not in_aligned_set(Aspect("repeat_protein", "chicken"), _candidate(["Chicken", "Rice"]))


def test_the_no_model_stand_in_answers_extraction_validly() -> None:
    """Dimension 4's mechanics run (no model call) scored 0.067 because this stand-in returned an empty
    ExtractionAnswer, which now requires request_summary."""
    import asyncio

    from eval.dimension4 import _NoModel
    from mealsight.perception.models import ExtractionAnswer

    answer = asyncio.run(_NoModel().complete_json("p", ExtractionAnswer, "m"))
    assert isinstance(answer, ExtractionAnswer) and answer.request_summary
