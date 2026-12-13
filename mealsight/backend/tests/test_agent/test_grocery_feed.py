"""What the recommendation hands the grocery list, and how the recipe's Missing list is built.

The reproduction is a real recommendation: Pierogi, with olive oil and "all purpose flour" in the
pantry. The recipe printed four ingredients as not on hand (butter, sour cream, flour, baking
powder) but the grocery list only had two, because butter is covered by a substitute (so it was
not in missing_items) and flour is on hand under a different name."""

from __future__ import annotations

from typing import Any

from mealsight.agent.nodes.generate_output import _build_matched_ingredients, _grocery_ingredients
from mealsight.matching import RecipeIngredientInput as Line
from mealsight.matching import match_recipe
from mealsight.matching.substitutions import SubstitutionOption

_LINES = [
    Line(name="Butter", importance="important"),
    Line(name="Sour Cream", importance="important"),
    Line(name="Flour", importance="important"),
    Line(name="Baking Powder", importance="important"),
    Line(name="Eggs", importance="critical"),
]
_PANTRY = ["all purpose flour", "olive oil", "egg"]
_SYNONYMS = {"flour": "all purpose flour"}
_SUBSTITUTIONS = {
    "butter": [SubstitutionOption(substitute="olive oil", ratio="3:4", flavor_impact="noticeable")]
}


def _entry() -> dict[str, Any]:
    result = match_recipe(_LINES, _PANTRY, _SUBSTITUTIONS, _SYNONYMS)
    return result.model_dump(mode="json")


def test_matched_flour_is_remembered_under_the_recipes_own_spelling() -> None:
    matched = {item["name"]: item["recipe_name"] for item in _entry()["matched_items"]}
    assert matched["all purpose flour"] == "Flour"


def test_the_recipe_does_not_list_a_matched_ingredient_as_missing() -> None:
    scaled = {"ingredients": [{"name": line.name, "quantity_display": "1", "unit": None} for line in _LINES]}

    have = {i["name"] for i in _build_matched_ingredients(_entry(), scaled)}

    assert "Flour" in have
    assert "Eggs" in have
    assert have.isdisjoint({"Butter", "Sour Cream", "Baking Powder"})


def test_the_grocery_feed_has_missing_substituted_and_partial_lines() -> None:
    entry = _entry()
    entry["partial_matches"] = [
        {"name": "bread flour", "pantry_match": "flour", "importance": "optional", "note": "n"}
    ]

    feed = {i["name"]: i for i in _grocery_ingredients(entry)}

    assert set(feed) == {"sour cream", "baking powder", "butter", "bread flour"}
    assert feed["sour cream"]["covered_note"] is None
    assert "olive oil" in feed["butter"]["covered_note"]
    assert feed["butter"]["importance"] == "important"
    assert "flour" in feed["bread flour"]["covered_note"]


def test_no_entry_means_an_empty_feed() -> None:
    assert _grocery_ingredients(None) == []
