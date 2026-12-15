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
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.models import GroceryListItem, GroceryListSection, GroceryPlanInfo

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


class AddItemBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: float | None = Field(default=None, gt=0, le=100000)
    unit: str | None = Field(default=None, max_length=40)


@router.post("/items")
async def add_item(body: AddItemBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Adds one item by hand to the active list; its store section is worked out from the name."""
    result = await manager.call_tool(
        "pantry_manager",
        "add_grocery_item",
        {"name": body.name, "quantity": body.quantity, "unit": body.unit},
    )
    return unwrap_mcp_result(result)


class EditItemBody(BaseModel):
    item_name: str = Field(min_length=1, max_length=200)
    # Only the fields sent are changed; an explicit null clears that field.
    name: str | None = Field(default=None, min_length=1, max_length=200)
    quantity: float | None = Field(default=None, gt=0, le=100000)
    unit: str | None = Field(default=None, max_length=40)


@router.patch("/{list_id}/items")
async def edit_item(list_id: int, body: EditItemBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Renames an item or changes its quantity or unit (it then counts as the user's own line)."""
    changes = body.model_dump(include=body.model_fields_set - {"item_name"})
    result = await manager.call_tool(
        "pantry_manager",
        "edit_grocery_item",
        {"list_id": list_id, "item_name": body.item_name, "changes": changes},
    )
    return unwrap_mcp_result(result)


class RemoveItemsBody(BaseModel):
    item_names: list[str] | None = Field(default=None, max_length=300)
    # Every ticked item ("clear completed").
    checked_only: bool = False


@router.post("/{list_id}/items/remove")
async def remove_items(list_id: int, body: RemoveItemsBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Removes items, or every ticked one. The response carries what was removed, for an undo."""
    result = await manager.call_tool(
        "pantry_manager",
        "remove_grocery_items",
        {"list_id": list_id, "item_names": body.item_names, "checked_only": body.checked_only},
    )
    return unwrap_mcp_result(result)


class RestoreItemsBody(BaseModel):
    items: list[GroceryListItem] = Field(max_length=300)


@router.post("/{list_id}/items/restore")
async def restore_items(list_id: int, body: RestoreItemsBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Puts removed items back (the undo of a remove)."""
    result = await manager.call_tool(
        "pantry_manager",
        "restore_grocery_items",
        {"list_id": list_id, "items": [item.model_dump(mode="json") for item in body.items]},
    )
    return unwrap_mcp_result(result)


@router.get("/suggestions")
async def get_suggestions(manager: MCPManagerDep, timezone: str | None = None) -> dict[str, Any]:
    """Pantry items worth buying again (nearly empty, or expired or close), minus what is on the list."""
    result = await manager.call_tool("pantry_manager", "get_grocery_suggestions", {"timezone": timezone})
    return unwrap_mcp_result(result)


class DismissBody(BaseModel):
    names: list[str] = Field(min_length=1, max_length=100)


@router.post("/suggestions/dismiss")
async def dismiss_suggestions(body: DismissBody, manager: MCPManagerDep) -> dict[str, Any]:
    """ "Not now": these stay off the suggestions while they still qualify."""
    result = await manager.call_tool("pantry_manager", "dismiss_grocery_suggestions", {"names": body.names})
    return unwrap_mcp_result(result)


class StockBody(BaseModel):
    items: list[ConfirmItem] = Field(min_length=1, max_length=50)
    timezone: str | None = None


@router.post("/{list_id}/stock")
async def stock_items(list_id: int, body: StockBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Adds bought lines to the pantry through the one pantry add path, and marks them stocked."""
    result = await manager.call_tool(
        "pantry_manager",
        "stock_grocery_items",
        {
            "list_id": list_id,
            "items": [item.model_dump() for item in body.items],
            "timezone": body.timezone,
        },
    )
    return unwrap_mcp_result(result)
