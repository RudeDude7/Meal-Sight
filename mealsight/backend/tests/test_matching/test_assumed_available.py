"""Water and ice are tagged, not removed, and tagging never reaches the matcher."""

from __future__ import annotations

import pytest

from mealsight.matching import MatchResult, match_recipe
from mealsight.matching import RecipeIngredientInput as Line
from mealsight.matching.assumed_available import ASSUMED_AVAILABLE, is_assumed_available
from mealsight.matching.unlock import UnlockStep
from mealsight.pantry.models import (
    GroceryListItem,
)
from mealsight.recipe_engine.models import ScaledIngredient


@pytest.mark.parametrize(
    "name",
    [
        "Water",
        "water",
        "cold water",
        "Cold Water",
        "boiling water",
        "tap water",
        "warm water",
        "ice",
        "Ice cubes",
    ],
)
def test_water_and_ice_in_their_ordinary_spellings_are_assumed_available(name: str) -> None:
    assert is_assumed_available(name)


@pytest.mark.parametrize(
    "name",
    ["rose water", "orange blossom water", "coconut water", "water chestnut", "salt", "pepper", "olive oil"],
)
def test_real_grocery_items_are_never_assumed(name: str) -> None:
    assert not is_assumed_available(name)


def test_the_set_is_only_water_and_ice() -> None:
    assert all("water" in n or "ice" in n for n in ASSUMED_AVAILABLE)


def _item(name: str, manual: bool = False) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[],
        needed_for=[],
        importance="important",
        section="other",
        is_staple=False,
        verify_note=None,
        manual=manual,
    )


def test_a_grocery_line_carries_the_tag_in_what_is_sent_and_read_back() -> None:
    sent = _item("water").model_dump(mode="json")

    assert sent["assumed_available"] is True
    assert GroceryListItem.model_validate(sent).assumed_available is True
    assert _item("flour").model_dump(mode="json")["assumed_available"] is False


def test_a_line_the_user_typed_is_never_tagged() -> None:
    assert _item("water", manual=True).assumed_available is False


def test_a_recipe_line_and_an_unlock_step_carry_the_same_tag() -> None:
    line = ScaledIngredient(name="Cold Water", quantity_display="1", unit="cup", importance="important")
    step = UnlockStep(name="water", importance="important", unlocks=["Soup"])

    assert line.model_dump(mode="json")["assumed_available"] is True
    assert step.model_dump(mode="json")["assumed_available"] is True


@pytest.mark.parametrize(
    "name",
    ["bottled water", "Bottled Water", "sparkling water", "mineral water", "spring water", "soda water"],
)
def test_water_bought_as_a_product_is_not_assumed(name: str) -> None:
    """The normaliser folds "bottled water" into "water" (it drops "bottled"); it is still a purchase."""
    assert not is_assumed_available(name)


def _match(lines: list[Line], pantry: list[str]) -> MatchResult:
    return match_recipe(lines, pantry, {}, {})


def test_water_counts_as_on_hand_for_the_score() -> None:
    lines = [Line(name="Leek", importance="critical"), Line(name="Water", importance="important")]

    result = _match(lines, ["leek"])

    assert result.missing_items == []
    assert [(m.name, m.recipe_name) for m in result.matched_items] == [("leek", "Leek"), ("water", "Water")]
    assert result.match_score == 1.0
    assert result.can_cook


def test_water_no_longer_uses_up_the_gap_allowance() -> None:
    """Five required lines allow one to be missing. Salt is one; water used to be the second."""
    have = [Line(name=n, importance="important") for n in ("Leek", "Carrot", "Onion")]
    salt = Line(name="Salt", importance="important")
    water = Line(name="Water", importance="important")

    result = _match([*have, salt, water], ["leek", "carrot", "onion"])

    assert [m.name for m in result.missing_items] == ["salt"]
    assert result.can_cook
    # The same recipe with a second real line in place of water is still over the allowance.
    other = Line(name="Parsley", importance="important")
    assert not _match([*have, salt, other], ["leek", "carrot", "onion"]).can_cook


def test_ice_and_boiling_water_are_on_hand_too() -> None:
    lines = [
        Line(name="Leek", importance="important"),
        Line(name="Boiling Water", importance="important"),
        Line(name="Ice", importance="important"),
    ]

    assert _match(lines, ["leek"]).missing_items == []


@pytest.mark.parametrize("name", ["Bottled Water", "Sparkling Water", "Rose Water", "Coconut Water"])
def test_water_that_is_a_purchase_is_still_missing(name: str) -> None:
    lines = [Line(name="Leek", importance="important"), Line(name=name, importance="important")]

    result = _match(lines, ["leek"])

    assert len(result.missing_items) == 1


def test_a_pantry_row_for_water_changes_nothing() -> None:
    lines = [Line(name="Leek", importance="important"), Line(name="Water", importance="important")]

    assert _match(lines, ["leek", "water"]).match_score == _match(lines, ["leek"]).match_score
