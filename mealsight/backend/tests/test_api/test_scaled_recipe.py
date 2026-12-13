"""GET /api/recipes/{id}/scaled: how a History entry is re-opened. It takes only a recipe id and a serving
count, so it cannot return anything about a pantry or a past request."""

from __future__ import annotations

from mealsight.agent.mcp_client import ToolCallResult
from tests.test_api.test_app import FakeManager, running_client

RECIPE = {"id": "r1", "name": "Omelette", "servings_base": 4, "steps": ["Whisk.", "Cook."]}
SCALED = {"id": "r1", "name": "Omelette", "target_servings": 2, "ingredients": []}
NUTRITION = {"recipe_id": "r1", "servings": 2, "calories": 300.0, "coverage_pct": 100.0}


def _manager(nutrition: ToolCallResult | None = None) -> FakeManager:
    return FakeManager(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=RECIPE),
            ("recipe_engine", "scale_recipe"): ToolCallResult(success=True, data=SCALED),
            ("recipe_engine", "calculate_nutrition"): nutrition
            or ToolCallResult(success=True, data=NUTRITION),
        }
    )


async def test_scaled_recipe_returns_detail_scaled_and_nutrition_at_the_requested_servings() -> None:
    manager = _manager()
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/recipes/r1/scaled", params={"servings": 2})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"recipe", "scaled", "nutrition"}
    assert body["recipe"]["steps"] == ["Whisk.", "Cook."]
    calls = {name: args for _s, name, args in manager.calls}
    assert calls["scale_recipe"] == {"recipe_id": "r1", "target_servings": 2}
    assert calls["calculate_nutrition"] == {"recipe_id": "r1", "servings": 2}


async def test_servings_default_to_the_recipes_own_base() -> None:
    manager = _manager()
    async with running_client(manager) as (client, _m):
        await client.get("/api/recipes/r1/scaled")

    scale = next(args for _s, name, args in manager.calls if name == "scale_recipe")
    assert scale["target_servings"] == 4


async def test_nutrition_that_cannot_be_computed_is_null_not_an_error() -> None:
    manager = _manager(ToolCallResult(success=True, data={"error": "not_found", "message": "x"}))
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/recipes/r1/scaled", params={"servings": 2})

    assert response.status_code == 200
    assert response.json()["nutrition"] is None


async def test_a_recipe_that_no_longer_exists_is_a_404() -> None:
    manager = FakeManager(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(
                success=True, data={"error": "not_found", "message": "No recipe 'gone'."}
            )
        }
    )
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/recipes/gone/scaled")

    assert response.status_code == 404


async def test_servings_out_of_range_is_rejected() -> None:
    async with running_client(_manager()) as (client, _m):
        response = await client.get("/api/recipes/r1/scaled", params={"servings": 0})

    assert response.status_code == 422
