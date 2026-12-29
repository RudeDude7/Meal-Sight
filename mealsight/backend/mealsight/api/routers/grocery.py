"""GET /api/grocery-list — a thin proxy onto pantry_manager's own
get_grocery_list tool through the shared MCPClientManager.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.errors import APIError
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
    # How many of the plan's days could not be resolved to a recipe when the client built this list. A list
    # built from days nobody could read is built from nothing, so it is refused (see put_plan_grocery_list).
    unresolved_days: int = Field(default=0, ge=0, le=14)
    # When the plan's sections were worked out against the pantry (UTC, ISO), as the plan result says. Missing
    # means unknown, which the list treats as older than any purchase.
    evaluated_at: str | None = Field(default=None, max_length=64)


@router.put("/plan")
async def put_plan_grocery_list(body: PlanListBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Makes the plan's shopping list the active grocery list (updating it in place for the same plan_id).

    Refused (409) when any day of the plan could not be resolved: the list would be missing what those days
    need, and updating in place would remove what the real list already holds for them. The list is left as it
    was. This guards every cause (a recipe that was removed, a service that could not be reached)."""
    if body.unresolved_days:
        days = "day" if body.unresolved_days == 1 else "days"
        raise APIError(
            409,
            "plan_unresolved",
            f"{body.unresolved_days} {days} of this plan could not be read (the recipe is unavailable or the "
            "recipe service could not be reached), so the Grocery list was not changed. Swap or remove "
            "those days, or try again in a moment.",
        )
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
            "evaluated_at": body.evaluated_at,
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


class NamesBody(BaseModel):
    names: list[str] = Field(min_length=1, max_length=50)


@router.post("/{list_id}/match")
async def match_lines(list_id: int, body: NamesBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Read only: which lines of this list each name matches. Nothing is changed."""
    result = await manager.call_tool(
        "pantry_manager", "match_grocery_lines", {"list_id": list_id, "names": body.names}
    )
    return unwrap_mcp_result(result)


@router.post("/{list_id}/bought")
async def mark_bought(list_id: int, body: NamesBody, manager: MCPManagerDep) -> dict[str, Any]:
    """Takes these lines off the list as bought, without touching the pantry. Only ever called when the user
    said so: photographing groceries never does it on its own."""
    result = await manager.call_tool(
        "pantry_manager", "mark_grocery_bought", {"list_id": list_id, "names": body.names}
    )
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
