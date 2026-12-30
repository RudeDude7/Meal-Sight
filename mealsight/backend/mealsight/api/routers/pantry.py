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

import json
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Form, Path, Request, UploadFile
from pydantic import BaseModel

from mealsight.api.dependencies import MCPManagerDep, RateLimiterDep, ScansDep
from mealsight.api.errors import APIError
from mealsight.api.mcp_proxy import unwrap_mcp_result
from mealsight.config.settings import settings
from mealsight.db import get_recipe_db
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry import ConfirmItem, DetectedItem, propose_items
from mealsight.pantry.amounts import to_package_amount
from mealsight.pantry.expiry import ExpiryInputError, resolve_timezone
from mealsight.pantry.size_needs import size_unit_fit, sizes_needed
from mealsight.perception.processor import VISION_UNAVAILABLE_NOTE, analyze_fridge_photo
from mealsight.perception.validation import BYTES_PER_MB, ImageValidationError, validate_image
from mealsight.utils.images import normalize_image

# Row ids are SQLite integers; a longer one is not an id (and would fail inside the database).
MAX_ROW_ID = 2**53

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
    # A real amount for a packaged item: the size of ONE container and how much is left across all of them, in
    # any weight or volume unit (stored as g or ml). package_amount: null stops tracking the amount.
    package_amount: float | None = None
    package_amount_unit: str | None = None
    remaining_amount: float | None = None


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


@router.get("/sizes-needed")
async def sizes_needed_route(manager: MCPManagerDep) -> dict[str, Any]:
    """The rows that need a container size before cooking can use them, most used first, each with how many
    recipes have a line that a size would let come off it. Computed from the pantry as it is and the whole
    recipe corpus, with the same test the cook's receipt applies."""
    pantry = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_pantry", {}))
    recipes_db = get_recipe_db()
    synonyms = await load_synonym_map(recipes_db)
    recipes = [
        json.loads(row["ingredients"])
        for row in await recipes_db.fetch_all("SELECT ingredients FROM recipes")
    ]
    needs = sizes_needed(
        pantry.get("items", []),
        recipes,
        lambda name: resolve_canonical(normalize_ingredient(name), synonyms),
    )
    return {"items": [asdict(need) for need in needs], "count": len(needs)}


@router.get("/{item_id}/size-units")
async def size_units_route(item_id: int, manager: MCPManagerDep) -> dict[str, Any]:
    """Which container units (g, ml) the recipes can be drawn from this row in: for each, how many of the
    recipe lines that use the ingredient it converts, and the recipe units that it cannot. The edit form
    warns from this before a size is saved in a unit that would leave the row unusable."""
    pantry = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_pantry", {}))
    row = next((r for r in pantry.get("items", []) if r.get("id") == item_id), None)
    if row is None:
        raise APIError(404, "not_found", "That pantry item no longer exists.")
    recipes_db = get_recipe_db()
    synonyms = await load_synonym_map(recipes_db)
    recipes = [
        json.loads(r["ingredients"]) for r in await recipes_db.fetch_all("SELECT ingredients FROM recipes")
    ]
    fit = size_unit_fit(row, recipes, lambda name: resolve_canonical(normalize_ingredient(name), synonyms))
    return asdict(fit)


@router.patch("/{item_id}")
async def edit_pantry_item(
    item_id: int, body: PantryItemEditRequest, manager: MCPManagerDep, timezone: str | None = None
) -> dict[str, Any]:
    """Sets absolute values on one row (name, quantity, unit, category). PATCH /api/pantry, on the collection,
    stays add-only: it is for sightings, where "add this much more" is the right meaning."""
    changes = {
        field: getattr(body, field) for field in body.model_fields_set if field != "package_amount_unit"
    }
    amount_fields = {"package_amount", "remaining_amount"} & set(changes)
    if amount_fields and not (amount_fields == {"package_amount"} and changes["package_amount"] is None):
        for field in amount_fields:
            if changes[field] is None:
                continue
            converted = to_package_amount(changes[field], body.package_amount_unit)
            if converted is None:
                raise APIError(
                    400,
                    "invalid_amount_unit",
                    "Give the amount in a weight or volume unit (g, kg, oz, lb, ml, l, cup).",
                )
            changes[field] = converted[0]
            changes["package_unit"] = converted[1]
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


@router.get("/aliases")
async def list_aliases(manager: MCPManagerDep) -> dict[str, Any]:
    """The corrections remembered for hedged photo readings."""
    return unwrap_mcp_result(await manager.call_tool("pantry_manager", "list_pantry_aliases", {}))


@router.delete("/aliases/{vision_key}")
async def forget_alias(vision_key: str, manager: MCPManagerDep) -> dict[str, Any]:
    """Forgets one remembered correction."""
    result = unwrap_mcp_result(
        await manager.call_tool("pantry_manager", "forget_pantry_alias", {"vision_key": vision_key})
    )
    if not result.get("forgotten"):
        raise APIError(404, "not_found", "No remembered correction with that key.")
    return result


@router.delete("/{item_id}")
async def delete_pantry_item(
    item_id: Annotated[int, Path(ge=1, le=MAX_ROW_ID)], manager: MCPManagerDep
) -> dict[str, Any]:
    """Deletes one row by id. Resolves by id and not by name-plus-quantity, so a row whose quantity is
    unknown (vision often cannot tell) deletes like any other."""
    result = unwrap_mcp_result(
        await manager.call_tool("pantry_manager", "delete_pantry_items", {"item_ids": [item_id]})
    )
    outcome = result["outcomes"][0]
    if outcome["status"] == "not_found":
        raise APIError(404, "not_found", f"No pantry item found with id {item_id}.")
    if outcome["status"] == "failed":
        raise APIError(500, "delete_failed", "That item could not be deleted. Try again in a moment.")
    return result


class PantryConfirmRequest(BaseModel):
    scan_id: str
    items: list[ConfirmItem]
    timezone: str | None = None


class PantryAddRequest(BaseModel):
    """One item typed in by hand. Same shape as a reviewed capture item (expiry fields included)."""

    item: ConfirmItem
    timezone: str | None = None


@router.post("/add")
async def add_pantry_item(body: PantryAddRequest, manager: MCPManagerDep) -> dict[str, Any]:
    """Adds one hand-typed item through the same checked path as the grocery capture (a name that is only
    packaging words, a bad unit or a bad date is refused with the reason), adding to the quantity when the
    pantry already has it. Category "auto" works the category out from the name."""
    if body.timezone:
        try:
            resolve_timezone(body.timezone)
        except ExpiryInputError as exc:
            raise APIError(400, "invalid_timezone", str(exc)) from exc
    result = unwrap_mcp_result(
        await manager.call_tool(
            "pantry_manager",
            "confirm_pantry_items",
            {"items": [body.item.model_dump()], "timezone": body.timezone},
        )
    )
    outcome = result["outcomes"][0]
    if outcome["status"] == "failed":
        raise APIError(422, "invalid_item", str(outcome.get("error") or "That item could not be added."))
    return result


@router.post("/scan")
async def scan_groceries(
    request: Request,
    scans: ScansDep,
    rate_limiter: RateLimiterDep,
    image: UploadFile,
    timezone: str | None = Form(default=None),
) -> dict[str, Any]:
    """Reads a photo of groceries and PROPOSES pantry items. Writes nothing.

    This is the deliberate counterpart of the Home page, which merges what vision finds straight into
        the pantry. It uses the same perception code (analyze_fridge_photo: validation, MPO handling,
        the vision call, canonical names, categories) and stops there: the response is editable
        proposals, each carrying what vision reported (null stays null), the category and shelf-life
        estimate from the reference table, and what the pantry already holds under that name. `scan_id`
        is a single-use ticket that POST /api/pantry/confirm spends.

    "Found nothing" and "could not be read" are told apart: `vision_failed` is true only when the vision
        provider was unreachable or its answer unusable; `note` carries whichever explanation applies.
    """
    client_ip = request.client.host if request.client else "unknown"
    # A refused photo (too large, not an image, no photo) hands its slot back; see
    # SubmissionRateLimiter.admitted.
    with rate_limiter.admitted(client_ip, too_many="Too many photos in a minute."):
        limit = int((settings.max_image_size_mb + 1) * BYTES_PER_MB)
        declared = request.headers.get("content-length")
        if declared is not None and int(declared) > limit:
            raise APIError(
                413, "payload_too_large", f"The photo is over the {settings.max_image_size_mb}MB limit."
            )
        if timezone:
            try:
                resolve_timezone(timezone)
            except ExpiryInputError as exc:
                raise APIError(400, "invalid_timezone", str(exc)) from exc

        raw = await image.read()
        if not raw:
            if image.filename:
                raise APIError(400, "empty_image", "The photo you sent is empty (0 bytes). Choose it again.")
            raise APIError(400, "no_image", "No photo was sent.")
        try:
            validate_image(raw)
        except ImageValidationError as exc:
            raise APIError(400, "invalid_image", str(exc)) from exc
        photo = normalize_image(raw)

    perception = await analyze_fridge_photo(photo)
    detected = [
        DetectedItem(
            name=item.name,
            quantity=item.quantity,
            unit=item.unit,
            category=item.category,
            freshness=item.freshness,
            confidence=item.confidence,
            vision_text=item.vision_text,
            uncertain=item.uncertain,
            corrected_from=item.corrected_from,
        )
        for item in perception.identified_items
    ]
    proposal = await propose_items(detected, timezone=timezone or None)
    return {
        **proposal.model_dump(mode="json"),
        "scan_id": scans.issue(),
        "note": perception.notes,
        "photo_quality": perception.photo_quality,
        "vision_failed": not detected and perception.notes == VISION_UNAVAILABLE_NOTE,
    }


@router.post("/confirm")
async def confirm_groceries(
    body: PantryConfirmRequest, manager: MCPManagerDep, scans: ScansDep
) -> dict[str, Any]:
    """Writes the items the user reviewed, and reports each item's outcome.

    `scan_id` must be an unspent ticket from POST /api/pantry/scan, and is spent here whether or not
        every item succeeds, so the same groceries cannot be added twice. When some items fail, the
        response carries `next_scan_id`: a fresh ticket for confirming just the ones that failed, after
        the user has fixed them.
    """
    if body.timezone:
        try:
            resolve_timezone(body.timezone)
        except ExpiryInputError as exc:
            raise APIError(400, "invalid_timezone", str(exc)) from exc
    if not scans.spend(body.scan_id):
        raise APIError(
            409,
            "scan_already_used",
            "These groceries were already added, or the scan has expired. Photograph them again to add more.",
        )
    result = unwrap_mcp_result(
        await manager.call_tool(
            "pantry_manager",
            "confirm_pantry_items",
            {"items": [item.model_dump() for item in body.items], "timezone": body.timezone},
        )
    )
    if result.get("failed_count"):
        result["next_scan_id"] = scans.issue()
    return result
