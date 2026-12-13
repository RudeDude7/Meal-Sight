"""The reported failure end to end: the grocery feed built from a real match, into the real list."""

from __future__ import annotations

from mealsight.agent.nodes.generate_output import _grocery_ingredients
from mealsight.db.connection import Database
from mealsight.pantry.grocery import create_grocery_list
from mealsight.pantry.models import RecipeMissingIngredients
from tests.test_agent.test_grocery_feed import _SYNONYMS, _entry


async def test_every_line_the_recipe_calls_missing_reaches_the_grocery_list(pantry_db: Database) -> None:
    """The reported failure end to end: nothing the recipe shows as needed may be absent from the list."""
    feed = _grocery_ingredients(_entry())
    recipe = RecipeMissingIngredients.model_validate(
        {"recipe_id": "53019", "recipe_name": "Pierogi", "missing_ingredients": feed}
    )

    result = await create_grocery_list([recipe], pantry_db=pantry_db, synonym_map=_SYNONYMS)

    items = {item.name: item for section in result.sections for item in section.items}
    assert {"butter", "sour cream", "baking powder"} <= set(items)
    assert items["butter"].is_staple and items["butter"].verify_note
    assert items["butter"].covered_note and "olive oil" in items["butter"].covered_note
    assert items["baking powder"].is_staple and items["baking powder"].covered_note is None
    assert items["sour cream"].is_staple is False
