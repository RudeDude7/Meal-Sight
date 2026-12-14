"""GET /api/grocery-list — a thin proxy onto pantry_manager's own
get_grocery_list tool through the shared MCPClientManager.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.mcp_proxy import unwrap_mcp_result
from mealsight.pantry.models import GroceryListSection, GroceryPlanInfo

router = APIRouter(prefix="/api/grocery-list", tags=["grocery"])


@router.get("")
async def get_grocery_list(manager: MCPManagerDep, list_id: int | None = None) -> dict[str, Any]:
    result = await manager.call_tool("pantry_manager", "get_grocery_list", {"list_id": list_id})
    return unwrap_mcp_result(result)


class PlanListBody(BaseModel):
    """A confirmed meal plan's shopping list, as the planner built it, and which plan it is."""

    plan_id: str = Field(min_length=1, max_length=64)
    start_date: date
    end_date: date
    day_count: int = Field(ge=1, le=14)
    recipes: list[str] = Field(default_factory=list, max_length=20)
    sections: list[GroceryListSection] = Field(max_length=8)
    # Names ticked on the plan before it was confirmed (used only when this replaces a different list).
    checked_names: list[str] = Field(default_factory=list, max_length=300)


@router.put("/plan")
async def put_plan_grocery_list(body: PlanListBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Makes the plan's shopping list the active grocery list (updating it in place for the same plan_id)."""
    plan = GroceryPlanInfo(
        plan_id=body.plan_id,
        start_date=body.start_date.isoformat(),
        end_date=body.end_date.isoformat(),
        day_count=body.day_count,
        recipes=body.recipes,
    )
    result = await manager.call_tool(
        "pantry_manager",
        "set_plan_grocery_list",
        {
            "plan": plan.model_dump(mode="json"),
            "sections": [section.model_dump(mode="json") for section in body.sections],
            "checked_names": body.checked_names,
        },
    )
    return unwrap_mcp_result(result)


class CheckBody(BaseModel):
    item_name: str = Field(min_length=1, max_length=200)
    checked: bool = True


@router.post("/{list_id}/check")
async def check_grocery_item(list_id: int, body: CheckBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Ticks or unticks one item; saved with the list."""
    result = await manager.call_tool(
        "pantry_manager",
        "set_grocery_item_checked",
        {"list_id": list_id, "item_name": body.item_name, "checked": body.checked},
    )
    return unwrap_mcp_result(result)
