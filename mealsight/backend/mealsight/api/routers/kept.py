"""The recommendation the user is working toward: keep it, see how close the pantry is to it, cook it,
drop it.

Progress is measured against the PANTRY, not against ticks: a tick means bought, the pantry means you have
it. The recipe is re-matched against the pantry as it is now (the same local, deterministic matcher a
recommendation used: no model call, so it answers in tens of milliseconds), which means any way of
stocking (a photo, a hand-add, the grocery list) gives the same result.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.mcp_proxy import unwrap_mcp_result
from mealsight.db import get_recipe_db
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.expiring import usable_pantry_names
from mealsight.pantry.grocery_kept import recommendation_lines
from mealsight.pantry.models import GroceryListSection, KeptRecommendation

router = APIRouter(prefix="/api/kept", tags=["kept"])


@router.get("")
async def get_kept(manager: MCPManagerDep) -> dict[str, Any]:
    """The kept recommendation and how far the pantry is from it. {"kept": null} when there is none."""
    started = time.monotonic()
    kept = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_kept_recommendation", {}))["kept"]
    if kept is None:
        return {"kept": None}

    recipe = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": kept["recipe_id"]})
    if not recipe.success:
        raise recipe.service_error()  # unreachable is not "no longer in the recipe database"
    exists = isinstance(recipe.data, dict) and "error" not in recipe.data
    age_days = (datetime.now(UTC) - datetime.fromisoformat(kept["kept_at"]).replace(tzinfo=UTC)).days
    base: dict[str, Any] = {"kept": kept, "recipe_exists": exists, "age_days": max(age_days, 0)}
    if not exists:
        return {**base, "ready": False, "total": len(kept["item_names"]), "have": 0, "still_needed": []}

    pantry = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_pantry", {}))
    names = usable_pantry_names(pantry.get("items", []))
    match = unwrap_mcp_result(
        await manager.call_tool(
            "recipe_engine",
            "match_ingredients",
            {"recipe_id": kept["recipe_id"], "available_ingredients": names},
        )
    )
    synonyms = await load_synonym_map(get_recipe_db())

    def canon(name: str) -> str:
        return resolve_canonical(normalize_ingredient(name), synonyms)

    missing_now = {canon(m["name"]) for m in match.get("missing_items", [])}
    wanted = [canon(n) for n in kept["item_names"]]
    still = [n for n in wanted if n in missing_now]
    return {
        **base,
        "ready": bool(match.get("can_cook")),
        "match_score": match.get("match_score"),
        "total": len(wanted),
        "have": len(wanted) - len(still),
        "still_needed": still,
        # What the recipe needs now that it did not when it was kept: the pantry has changed under it.
        "newly_missing": sorted(missing_now - set(wanted)),
        "critical_missing": match.get("critical_missing", []),
        "checked_in_ms": round((time.monotonic() - started) * 1000),
    }


class KeepBody(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    recipe_id: str = Field(min_length=1, max_length=64)
    recipe_name: str = Field(min_length=1, max_length=200)
    servings: int | None = Field(default=None, ge=1, le=100)
    # The recommendation's grocery list as returned: it also carries the user's hand-typed lines, and only the
    # lines generated for THIS recipe are kept (pantry.grocery_kept.recommendation_lines).
    sections: list[GroceryListSection] = Field(max_length=8)
    # True once the user has agreed to replace the recommendation already kept.
    replace: bool = False


@router.post("")
async def keep(body: KeepBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Keeps this recommendation and puts its missing items on the grocery list (a confirmed plan
    keeps its list)."""
    info = KeptRecommendation(
        session_id=body.session_id,
        recipe_id=body.recipe_id,
        recipe_name=body.recipe_name,
        servings=body.servings,
        item_names=[i.name for i in recommendation_lines(body.sections, body.recipe_name)],
    )
    result = await manager.call_tool(
        "pantry_manager",
        "keep_recommendation",
        {
            "info": info.model_dump(mode="json"),
            "sections": [s.model_dump(mode="json") for s in body.sections],
            "replace": body.replace,
        },
    )
    return unwrap_mcp_result(result)


class DropBody(BaseModel):
    # Items nothing was bought for leave the list; False keeps them there as plain lines.
    remove_unbought: bool = True


@router.post("/drop")
async def drop(body: DropBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Drops the commitment on purpose."""
    result = await manager.call_tool(
        "pantry_manager", "drop_kept_recommendation", {"remove_unbought": body.remove_unbought}
    )
    return unwrap_mcp_result(result)


@router.post("/finish")
async def finish(manager: MCPManagerDep) -> dict[str, Any]:
    """The kept recipe was cooked."""
    return unwrap_mcp_result(await manager.call_tool("pantry_manager", "finish_kept_recommendation", {}))
