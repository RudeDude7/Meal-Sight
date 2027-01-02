"""GET /api/recipes/{id}, GET /api/recipes/search, and GET /api/recipes/
by-ingredients — thin proxies onto recipe_engine's own get_recipe/
search_recipes/get_recipe_by_ingredients tools through the shared
MCPClientManager.

by-ingredients is registered BEFORE the {recipe_id} catch-all route,
same as search already is — FastAPI matches routes in declaration
order, so a specific path has to come before a path parameter that
would otherwise swallow it (a request for /api/recipes/by-ingredients
would otherwise resolve recipe_id="by-ingredients").

GET /api/recipes/{id}/scaled rebuilds a recipe at a serving count — detail, scaled ingredients and
per-serving nutrition — from the same three recipe_engine tools a live recommendation uses. It is how a
History entry is re-opened: nothing about the user's pantry or any past request goes in, so it can only
return what the recipe itself says, never a match or a reason.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.mcp_proxy import unwrap_mcp_result

router = APIRouter(prefix="/api/recipes", tags=["recipes"])


@router.get("/search")
async def search_recipes(
    manager: MCPManagerDep,
    dietary_filters: Annotated[list[str] | None, Query()] = None,
    max_cook_time: int | None = None,
    cuisine: str | None = None,
    meal_type: str | None = None,
    max_results: int = 20,
) -> dict[str, Any]:
    arguments = {
        "dietary_filters": dietary_filters,
        "max_cook_time": max_cook_time,
        "cuisine": cuisine,
        "meal_type": meal_type,
        "max_results": max_results,
    }
    result = await manager.call_tool("recipe_engine", "search_recipes", arguments)
    # The response carries `unenforced_restrictions`: requested restrictions the system cannot check.
    # Results are NOT filtered by those, and a consumer must not read them as if they were.
    return unwrap_mcp_result(result)


@router.get("/by-ingredients")
async def get_recipe_by_ingredients(
    manager: MCPManagerDep,
    # A REQUIRED list[str] with no default is otherwise ambiguous to
    # FastAPI (it defaults an unannotated required list-typed parameter
    # to a REQUEST BODY field, not a query param, since a query param
    # is normally expected to have a default) — Query(...) forces the
    # query-param interpretation this GET endpoint actually needs.
    ingredients: Annotated[list[str], Query()],
    minimum_match_percentage: float | None = None,
    mode: Literal["uses_list", "cookable"] = "uses_list",
) -> dict[str, Any]:
    """mode "uses_list" (default): recipes ranked by how much of the SUPPLIED list they use, for a short
    list ("recipes using onion"); minimum_match_percentage defaults to 0.6. mode "cookable": recipes the
    supplied items can cook, ranked by how much of each RECIPE they cover, for a whole pantry."""
    arguments: dict[str, Any] = {"ingredients": ingredients, "mode": mode}
    if minimum_match_percentage is not None:
        arguments["minimum_match_percentage"] = minimum_match_percentage
    result = await manager.call_tool("recipe_engine", "get_recipe_by_ingredients", arguments)
    return unwrap_mcp_result(result)


@router.get("/{recipe_id}")
async def get_recipe(recipe_id: str, manager: MCPManagerDep) -> dict[str, Any]:
    result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": recipe_id})
    return unwrap_mcp_result(result)


@router.get("/{recipe_id}/scaled")
async def get_scaled_recipe(
    recipe_id: str,
    manager: MCPManagerDep,
    servings: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> dict[str, Any]:
    """{"recipe": get_recipe, "scaled": scale_recipe, "nutrition": calculate_nutrition or null}.

    servings defaults to the recipe's own base count. Nutrition is null, not an error, when it cannot be
    computed: the recipe is still worth showing without it."""
    recipe = unwrap_mcp_result(
        await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": recipe_id})
    )
    target = servings or int(recipe.get("servings_base") or 1)
    scaled = unwrap_mcp_result(
        await manager.call_tool(
            "recipe_engine", "scale_recipe", {"recipe_id": recipe_id, "target_servings": target}
        )
    )
    nutrition_result = await manager.call_tool(
        "recipe_engine", "calculate_nutrition", {"recipe_id": recipe_id, "servings": target}
    )
    if not nutrition_result.success:
        raise nutrition_result.service_error()  # unreachable is not "this recipe has no nutrition data"
    nutrition = (
        nutrition_result.data
        if isinstance(nutrition_result.data, dict) and "error" not in nutrition_result.data
        else None
    )
    return {"recipe": recipe, "scaled": scaled, "nutrition": nutrition}


@router.get("/{recipe_id}/pantry-check")
async def get_pantry_check(recipe_id: str, manager: MCPManagerDep) -> dict[str, Any]:
    """What cooking this recipe now would meet: {"pantry_count", "can_cook", "missing_ingredient_names",
    "assumed_staples"}. The same match a recommendation and a plan day use, run against the pantry as it is.
    It is how a recipe page reached from an uncookable result says what is missing BEFORE the Cook button."""
    pantry = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_pantry", {}))
    names = [str(item["name"]) for item in pantry.get("items", [])]
    match = unwrap_mcp_result(
        await manager.call_tool(
            "recipe_engine", "match_ingredients", {"recipe_id": recipe_id, "available_ingredients": names}
        )
    )
    return {
        "pantry_count": len(names),
        "can_cook": bool(match.get("can_cook")),
        "missing_ingredient_names": [str(m["name"]) for m in match.get("missing_items") or []],
        "assumed_staples": list(match.get("assumed_staples") or []),
    }
