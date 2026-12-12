"""GET/PATCH /api/pantry, GET /api/pantry/expiring, DELETE /api/pantry/
{item_id} — thin proxies onto pantry_manager's own get_pantry/
update_pantry/flag_expiring/remove_items tools through the shared
MCPClientManager. No direct database access here; every response is
exactly what the MCP tool itself returned (translated through
mealsight.api.mcp_proxy for error shapes).

DELETE by item_id specifically needs two real calls, not one:
remove_items itself only ever addresses an item by NAME plus a
quantity to remove, never by row id — so this endpoint first calls
get_pantry to resolve the id to a name and its current quantity, then
calls remove_items with that full quantity to delete the row outright,
rather than the API layer inventing a remove-by-id tool that doesn't
exist on the MCP server.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.errors import APIError
from mealsight.api.mcp_proxy import unwrap_mcp_result

router = APIRouter(prefix="/api/pantry", tags=["pantry"])


class PantryItemPayload(BaseModel):
    name: str
    quantity: float | None = None
    unit: str | None = None
    category: str
    freshness_status: str = "fresh"


class PantryItemEditRequest(BaseModel):
    """Absolute edits to one row. Only the fields actually sent are changed (so `quantity: null` means
    "unknown" while leaving `quantity` out means "leave it")."""

    name: str | None = None
    quantity: float | None = None
    unit: str | None = None
    category: str | None = None
    # Expiry. Either the date printed on the pack (YYYY-MM-DD; null goes back to the shelf-life estimate),
    # or a manufacture date plus how long it lasts. See mealsight/pantry/expiry.py.
    expiry_date: str | None = None
    manufactured_date: str | None = None
    duration_value: int | None = None
    duration_unit: str | None = None


class PantryBulkDeleteRequest(BaseModel):
    ids: list[int]


class PantryUpdateRequest(BaseModel):
    items: list[PantryItemPayload]


@router.get("")
async def get_pantry(
    manager: MCPManagerDep,
    category: str | None = None,
    freshness_filter: str | None = None,
    search: str | None = None,
    timezone: str | None = None,
) -> dict[str, Any]:
    """`timezone` (the viewer's IANA zone) decides what "today" is for days_remaining. The response says which
    date and zone it counted from (as_of_date, timezone), so a page can show the date the numbers mean."""
    arguments = {
        "category": category,
        "freshness_filter": freshness_filter,
        "search": search,
        "timezone": timezone,
    }
    result = await manager.call_tool("pantry_manager", "get_pantry", arguments)
    return unwrap_mcp_result(result)


@router.patch("")
async def update_pantry(body: PantryUpdateRequest, manager: MCPManagerDep) -> dict[str, Any]:
    arguments = {"items": [item.model_dump() for item in body.items]}
    result = await manager.call_tool("pantry_manager", "update_pantry", arguments)
    return unwrap_mcp_result(result)


@router.get("/expiring")
async def get_expiring_pantry_items(
    manager: MCPManagerDep, days_threshold: int | None = None, timezone: str | None = None
) -> dict[str, Any]:
    """flag_expiring's own real suggested_action strings ("use today",
    "freeze to extend", ...) previously existed only as an MCP tool with
    no REST route — added here, thin-proxy style like every other
    endpoint in this router, specifically so the frontend can render the
    backend's own real copy rather than a second, drift-prone
    reimplementation of _suggest_action's category-default table."""
    result = await manager.call_tool(
        "pantry_manager", "flag_expiring", {"days_threshold": days_threshold, "timezone": timezone}
    )
    return unwrap_mcp_result(result)


@router.patch("/{item_id}")
async def edit_pantry_item(
    item_id: int, body: PantryItemEditRequest, manager: MCPManagerDep, timezone: str | None = None
) -> dict[str, Any]:
    """Sets absolute values on one row (name, quantity, unit, category). PATCH /api/pantry, on the collection,
    stays add-only: it is for sightings, where "add this much more" is the right meaning."""
    changes = {field: getattr(body, field) for field in body.model_fields_set}
    result = await manager.call_tool(
        "pantry_manager",
        "edit_pantry_item",
        {"item_id": item_id, "changes": changes, "timezone": timezone},
    )
    return unwrap_mcp_result(result)


@router.post("/delete")
async def delete_pantry_items(body: PantryBulkDeleteRequest, manager: MCPManagerDep) -> dict[str, Any]:
    """Deletes the given rows by id and returns each row's outcome (deleted, not_found, failed), so a
    partial failure is visible to the caller."""
    result = await manager.call_tool("pantry_manager", "delete_pantry_items", {"item_ids": body.ids})
    return unwrap_mcp_result(result)


@router.delete("/{item_id}")
async def delete_pantry_item(item_id: int, manager: MCPManagerDep) -> dict[str, Any]:
    """Deletes one row by id. Resolves by id and not by name-plus-quantity, so a row whose quantity is
    unknown (vision often cannot tell) deletes like any other."""
    result = unwrap_mcp_result(
        await manager.call_tool("pantry_manager", "delete_pantry_items", {"item_ids": [item_id]})
    )
    outcome = result["outcomes"][0]
    if outcome["status"] == "not_found":
        raise APIError(404, "not_found", f"No pantry item found with id {item_id}.")
    if outcome["status"] == "failed":
        raise APIError(500, "delete_failed", f"Could not delete this item: {outcome.get('error')}")
    return result
