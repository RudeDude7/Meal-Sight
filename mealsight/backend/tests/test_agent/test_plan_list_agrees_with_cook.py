"""The plan's shopping list and a cook take the SAME amount of an item used whole, by construction: both call
pantry.deduction.amount_to_deduct. If the two roundings ever diverge again (the list summing exact fractions
while each cook takes a whole egg) these fail."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import _enrich_day
from mealsight.api.routers.cook import CookRequest, _plan_deduction
from mealsight.db import get_recipe_db
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.deduction import is_indivisible
from mealsight.pantry.grocery import create_grocery_list
from mealsight.pantry.models import MissingIngredientInput, RecipeMissingIngredients
from mealsight.recipe_engine.search import get_recipe
from tests.corpus import requires_seeded_corpus


class _Manager:
    """get_recipe / get_pantry / calculate_nutrition from fixed data; nothing else is called."""

    def __init__(self, recipe: dict[str, Any], pantry: list[dict[str, Any]] | None = None) -> None:
        self.recipe, self.pantry = recipe, pantry or []

    async def call_tool(
        self, server: str, tool: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if tool == "get_recipe":
            return ToolCallResult(success=True, data=self.recipe)
        if tool == "get_pantry":
            return ToolCallResult(success=True, data={"items": self.pantry})
        if tool == "calculate_nutrition":
            return ToolCallResult(success=True, data={})
        return ToolCallResult(success=False, error="unconfigured")


def _recipe(*lines: tuple[str, float | None, str | None]) -> dict[str, Any]:
    return {
        "id": "r1",
        "name": "Test",
        "servings_base": 4,
        "ingredients": [
            {"name": n, "quantity": q, "unit": u, "importance": "important"} for n, q, u in lines
        ],
    }


def _day(*names: str) -> Any:
    return SimpleNamespace(
        recipe_id="r1",
        name="Test",
        day_index=0,
        can_cook=False,
        missing_ingredient_names=list(names),
        covered_ingredients=[],
        matched_ingredient_names=[],
        matched_recipe_names={},
    )


async def _entry(recipe: dict[str, Any], servings: int, *names: str) -> dict[str, Any]:
    entry, *_ = await _enrich_day(_Manager(recipe), _day(*names), servings)  # type: ignore[arg-type]
    return entry


async def _quantities(recipe: dict[str, Any], servings: int, *names: str) -> dict[str, float | None]:
    entry = await _entry(recipe, servings, *names)
    return {i["name"]: i["quantity"] for i in entry["missing_ingredients"]}


async def test_an_item_used_whole_is_a_whole_one_per_cook_and_a_divisible_one_stays_exact() -> None:
    recipe = _recipe(("Eggs", 2, None), ("Chickpeas", 1, "can"), ("Tomatoes", 1, None), ("Flour", 1, "cup"))
    quantities = await _quantities(recipe, 1, "Eggs", "Chickpeas", "Tomatoes", "Flour")
    assert quantities == {"Eggs": 1.0, "Chickpeas": 1.0, "Tomatoes": 0.25, "Flour": 0.25}


async def test_a_larger_cook_is_whole_at_the_larger_count() -> None:
    """A cook day that also feeds a leftover day makes more portions: ONE cook, at the larger count."""
    assert await _quantities(_recipe(("Eggs", 2, None)), 3, "Eggs") == {"Eggs": 2.0}  # 1.5 eggs' worth


async def test_the_list_sums_what_each_cook_takes() -> None:
    """Four cooks of half an egg are four eggs; four cooks of a quarter tomato are one tomato."""
    entry = await _entry(_recipe(("Eggs", 2, None), ("Tomatoes", 1, None)), 1, "Eggs", "Tomatoes")
    plan = [
        RecipeMissingIngredients(
            recipe_id="r1",
            recipe_name="Test",
            missing_ingredients=[MissingIngredientInput(**i) for i in entry["missing_ingredients"]],
        )
        for _ in range(4)
    ]
    grocery = await create_grocery_list(plan, persist=False, synonym_map={})
    totals = {i.name: i.quantities[0].quantity for s in grocery.sections for i in s.items}
    assert totals == {"egg": 4.0, "tomato": 1.0}


async def test_four_cooks_of_a_tin_are_four_tins() -> None:
    entry = await _entry(_recipe(("Chickpeas", 1, "can")), 1, "Chickpeas")
    plan = [
        RecipeMissingIngredients(
            recipe_id="r1",
            recipe_name="Test",
            missing_ingredients=[MissingIngredientInput(**i) for i in entry["missing_ingredients"]],
        )
        for _ in range(4)
    ]
    grocery = await create_grocery_list(plan, persist=False, synonym_map={})
    assert [i.quantities[0].quantity for s in grocery.sections for i in s.items] == [4.0]


async def test_a_stock_cube_is_whole_by_its_written_name() -> None:
    quantities = await _quantities(_recipe(("Chicken Stock Cube", 1, None)), 1, "Chicken Stock Cube")
    assert quantities == {"Chicken Stock Cube": 1.0}


async def test_a_line_with_no_amount_stays_without_one() -> None:
    assert await _quantities(_recipe(("Salt", None, None)), 1, "Salt") == {"Salt": None}


@requires_seeded_corpus
@pytest.mark.parametrize("servings", [1, 2, 3, 5])
async def test_the_list_and_the_cook_agree_line_by_line_across_the_corpus(servings: int) -> None:
    """Every quantified line of a sample of real recipes, indivisible or not: what the list asks for for ONE
    cook is what the cook takes off a row that holds plenty."""
    db = get_recipe_db()
    synonyms = await load_synonym_map(db)
    rows = await db.fetch_all("SELECT id FROM recipes ORDER BY id")
    checked = whole = 0
    for row in rows[::5]:  # every fifth recipe: 50 of the 250
        recipe = (await get_recipe(db, str(row["id"]))).model_dump(mode="json")
        lines = [i for i in recipe["ingredients"] if i.get("quantity") is not None]
        keys = [normalize_ingredient(i["name"]) for i in lines]
        lines = [
            i for i, k in zip(lines, keys, strict=True) if keys.count(k) == 1
        ]  # a list line is found by name
        names = [i["name"] for i in lines]
        pantry = [
            {"id": n + 1, "name": i["name"], "quantity": 1000.0, "unit": i.get("unit")}
            for n, i in enumerate(lines)
        ]
        listed = await _quantities(recipe, servings, *names)
        request = CookRequest(recipe_id=str(row["id"]), servings_made=servings, ingredients_used=names)
        plan = await _plan_deduction(_Manager(recipe, pantry), request, recipe)  # type: ignore[arg-type]
        taken = {r["name"]: r["quantity_used"] for r in plan.to_remove if "quantity_used" in r}
        for line in lines:
            name = line["name"]
            if name not in taken or listed.get(name) is None:
                continue
            checked += 1
            assert listed[name] == pytest.approx(taken[name], abs=1e-6), (recipe["name"], name, servings)
            canonical = resolve_canonical(normalize_ingredient(name), synonyms)
            if is_indivisible(canonical, name, line.get("unit")):
                whole += 1
                assert listed[name] == round(listed[name])  # an item used whole is asked for whole
    assert checked > 100 and whole > 5
