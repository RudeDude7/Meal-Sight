"""The pantry-manager MCP server: a thin FastMCP transport shell over
mealsight.pantry. Every tool here validates its own input, calls
straight into an existing, independently-tested function, and
serializes the result (mealsight.mcp_servers.pantry_manager.
serialization) — no pantry, expiry, or grocery-list logic is
reimplemented in this file. If a rule about what "expiring soon" or
"which store section" means ever needs to change, it changes in the
underlying module, not here.

Deterministic, no LLM calls anywhere in this module either.
"""

from __future__ import annotations

from typing import Any, Literal, get_args

from fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict

from mealsight.db import get_pantry_db
from mealsight.mcp_servers.pantry_manager.serialization import (
    conflict_error,
    expiring_items_to_dict,
    grocery_list_to_dict,
    internal_error,
    not_found_error,
    pantry_items_to_dict,
    pantry_update_result_to_dict,
    removal_result_to_dict,
    validation_error,
    waste_log_result_to_dict,
    waste_stats_to_dict,
)
from mealsight.pantry import ConfirmItem, PantryEditError
from mealsight.pantry import aliases as _aliases
from mealsight.pantry import confirm_items as _confirm_items
from mealsight.pantry import create_grocery_list as _create_grocery_list
from mealsight.pantry import delete_items_by_id as _delete_items_by_id
from mealsight.pantry import edit_pantry_item as _edit_pantry_item
from mealsight.pantry import flag_expiring as _flag_expiring
from mealsight.pantry import get_grocery_list as _get_grocery_list
from mealsight.pantry import get_pantry as _get_pantry
from mealsight.pantry import get_waste_stats as _get_waste_stats
from mealsight.pantry import log_waste as _log_waste
from mealsight.pantry import remove_items as _remove_items
from mealsight.pantry import save_plan_grocery_list as _save_plan_grocery_list
from mealsight.pantry import set_grocery_item_checked as _set_grocery_item_checked
from mealsight.pantry import update_pantry as _update_pantry
from mealsight.pantry.expiry import ExpiryInputError, resolve_timezone, today_in
from mealsight.pantry.grocery_edit import add_grocery_item as _add_grocery_item
from mealsight.pantry.grocery_edit import edit_grocery_item as _edit_grocery_item
from mealsight.pantry.grocery_edit import remove_grocery_items as _remove_grocery_items
from mealsight.pantry.grocery_edit import restore_grocery_items as _restore_grocery_items
from mealsight.pantry.grocery_kept import drop_kept as _drop_kept
from mealsight.pantry.grocery_kept import finish_kept as _finish_kept
from mealsight.pantry.grocery_kept import get_kept as _get_kept
from mealsight.pantry.grocery_kept import keep_recommendation as _keep_recommendation
from mealsight.pantry.grocery_suggest import dismiss_suggestions as _dismiss_suggestions
from mealsight.pantry.grocery_suggest import grocery_suggestions as _grocery_suggestions
from mealsight.pantry.grocery_suggest import mark_lines_bought as _mark_lines_bought
from mealsight.pantry.grocery_suggest import match_list_lines as _match_list_lines
from mealsight.pantry.grocery_suggest import stock_grocery_items as _stock_grocery_items
from mealsight.pantry.models import (
    FreshnessFilter,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    KeptRecommendation,
    PantryItemInput,
    RecipeMissingIngredients,
    RemovalItemInput,
    WasteReason,
    WasteTimeRange,
)
from mealsight.pantry.waste import InvalidWasteReasonError
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.mcp_servers.pantry_manager")

mcp: FastMCP[Any] = FastMCP("pantry-manager")

_FRESHNESS_FILTERS: tuple[str, ...] = get_args(FreshnessFilter)
_WASTE_REASONS: tuple[str, ...] = get_args(WasteReason)
_WASTE_TIME_RANGES: tuple[str, ...] = get_args(WasteTimeRange)


class RemovalItem(BaseModel):
    """One item to remove from the pantry — the input shape for
    remove_items. used_for_recipe is not part of this shape: remove_items
    takes a single recipe_name that applies to the whole batch instead."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity_used: float
    # For a packaged item whose amount is tracked: draw this much of its remaining amount, in "g" or "ml".
    amount_used: float | None = None
    amount_unit: Literal["g", "ml"] | None = None


@mcp.tool
async def update_pantry(items: list[PantryItemInput]) -> dict[str, Any]:
    """Records what's currently in the pantry — typically the output of
    a vision analysis pass over a fridge/pantry photo, but any source of
    "here's what's on hand right now" works.

    IMPORTANT: this ADDS to existing quantities rather than replacing
    them, and it NEVER deletes a pantry row just because that item is
    absent from this batch — a single photo only ever sees part of a
    real kitchen, so an item matched by canonical name to an existing
    row gets its quantity increased and its freshness/last-seen data
    refreshed, while a genuinely new item is inserted fresh with an
    estimated shelf life. To decrease or remove pantry quantities (e.g.
    after cooking), use remove_items instead — never call update_pantry
    with a smaller quantity expecting it to subtract.

    Each item needs name, quantity, unit, category, and optionally
    freshness_status (defaults to "fresh"). freshness_status is the CONDITION seen in a photo ("fresh",
    "wilted", ...), not an expiry: it says nothing about dates (that is days_remaining), and is "fresh" for
    anything not observed otherwise.

    Returns {"added_count", "updated_count", "flagged_count", "details":
    [{"name", "canonical_name", "action": "added"|"updated",
    "quantity_after"}, ...], "flagged_items": [...]}. flagged_items lists
    pre-existing pantry rows that haven't been seen in a while (stale),
    regardless of whether this batch touched them — worth surfacing to
    a user even when this update didn't mention them at all.
    """
    try:
        db = get_pantry_db()
        result = await _update_pantry(items, pantry_db=db)
        return pantry_update_result_to_dict(result)
    except Exception:
        logger.error("update_pantry_failed", exc_info=True, item_count=len(items))
        return internal_error()


@mcp.tool
async def get_pantry(
    category: str | None = None,
    freshness_filter: str | None = None,
    search: str | None = None,
    timezone: str | None = None,
) -> dict[str, Any]:
    """Reads back what's currently believed to be in the pantry, with
    days_remaining computed per item. Use this to answer "what do I
    have" or "do I have X" questions, or before deciding what a recipe
    is still missing.

    freshness_filter (omit for no freshness filtering at all):
        "fresh" — only items still comfortably within their shelf life: days_remaining is known and above the
        expiring-soon threshold, and the condition a photo last observed is "fresh". Nothing expired or
        expiring soon is ever returned for "fresh".
        "expiring_soon" — only items at or below the configured
        expiring-soon threshold, including items already past their
        estimated shelf life. Prefer flag_expiring over this option when
        the goal is specifically "what needs to be used up soon" — it
        also sorts by urgency and adds a suggested_action per item.
        "all" — equivalent to omitting the filter.

    search matches as a case-insensitive substring against each item's
    canonical (normalized) name.

    timezone (an IANA name such as "America/New_York"; omit for UTC) decides what "today" is when counting
    days_remaining, so a caller that shows the user a clock can make the two agree.

    Returns {"items": [{"id", "name", "quantity", "unit", "category",
    "freshness_status", "estimated_shelf_days", "days_remaining",
    "added_date", "last_seen_date", "source", "expiry_date",
    "expiry_source" ("estimated" | "printed" | "derived"), "manufactured_date",
    "duration_value", "duration_unit"}, ...], "count": int, "as_of_date": "YYYY-MM-DD", "timezone": str}.
    days_remaining counts calendar days from as_of_date to expiry_date; it is null only for an estimate whose
    estimated_shelf_days is unknown. expiry_source says whether expiry_date is the date on the pack the user
    typed ("printed"), computed from a manufacture date plus a duration ("derived"), or a guess from the
    shelf-life table ("estimated").

    Returns a structured {"error": "validation_error", ...} naming the
    accepted freshness_filter values if it isn't one of them.
    """
    if freshness_filter is not None and freshness_filter not in _FRESHNESS_FILTERS:
        return validation_error(
            "freshness_filter",
            f"{freshness_filter!r} is not a recognized freshness_filter.",
            accepted=list(_FRESHNESS_FILTERS),
        )
    try:
        tz = resolve_timezone(timezone)
    except ExpiryInputError as exc:
        return validation_error("timezone", str(exc))
    try:
        db = get_pantry_db()
        today = today_in(tz)
        items = await _get_pantry(
            category=category,
            freshness_filter=freshness_filter or "all",  # type: ignore[arg-type]
            search=search,
            pantry_db=db,
            timezone=timezone,
            today=today,
        )
        return pantry_items_to_dict(items, as_of=today, timezone=tz.key)
    except Exception:
        logger.error("get_pantry_failed", exc_info=True, category=category, search=search)
        return internal_error()


@mcp.tool
async def remove_items(items: list[RemovalItem], recipe_name: str | None = None) -> dict[str, Any]:
    """Decrements pantry quantities for items actually consumed.

    IMPORTANT: call this AFTER cooking has actually been confirmed as
    having happened — not when a recipe is merely recommended or
    planned. Calling this for a recipe that hasn't actually been cooked
    yet will incorrectly empty the pantry.

    recipe_name (optional) is recorded against every item in this batch
    in the consumption log, for later history/analytics — pass the
    recipe that was cooked, or omit it for a removal not tied to any one
    recipe (e.g. throwing out spoiled food).

    Removing more than is actually on hand clamps at zero rather than
    going negative: quantity_removed is capped at what was really there,
    and discrepancy reports how much of the request that clamp had to
    drop (0 when the full amount was available). A row that reaches
    zero is deleted outright.

    A packaged item can carry a real amount (package_amount, remaining_amount in g or ml). To draw from it,
    pass amount_used and amount_unit ("g" or "ml") on the item: the remaining amount goes down and the
    container count (quantity) only drops when a container's worth is gone. The detail then also carries
    amount_unit, amount_requested, amount_removed, amount_remaining and containers_before.

    Returns {"details": [{"name", "canonical_name", "found",
    "quantity_requested", "quantity_removed", "quantity_remaining",
    "discrepancy", "deleted"}, ...]}. An item not found in the pantry at
    all is reported with found=false rather than raising.
    """
    try:
        db = get_pantry_db()
        removal_inputs = [
            RemovalItemInput(
                name=item.name,
                quantity_used=item.quantity_used,
                used_for_recipe=recipe_name,
                amount_used=item.amount_used,
                amount_unit=item.amount_unit,
            )
            for item in items
        ]
        result = await _remove_items(removal_inputs, pantry_db=db)
        return removal_result_to_dict(result)
    except Exception:
        logger.error("remove_items_failed", exc_info=True, item_count=len(items))
        return internal_error()


@mcp.tool
async def flag_expiring(days_threshold: int | None = None, timezone: str | None = None) -> dict[str, Any]:
    """Returns pantry items that need attention soon, sorted by urgency
    (already-expired items first), each with a suggested_action ("use
    today", "freeze to extend", "past its estimated shelf life — check it, and
    discard it if it has spoiled" (or "past the date on the pack — discard it" when the user typed
    the date), or "use within N days"). Use this over get_pantry's
    "expiring_soon" filter whenever the goal is specifically "what
    should I use up" — this tool also sorts by urgency and explains what
    to do about each item, which get_pantry does not.

    days_threshold (omit to use the configured default) is the cutoff in
    days: an item is included when its days_remaining is known and at or
    below this value. An item with unknown estimated shelf life is never
    included, since there's nothing to compare.

    timezone (an IANA name; omit for UTC) decides what "today" is, as in get_pantry.

    Returns {"items": [{"name", "quantity", "unit", "days_remaining",
    "suggested_action", "expiry_source"}, ...], "count": int}. An empty pantry (or none
    of it meeting the threshold) returns an empty list, not an error.

    Returns a structured {"error": "validation_error", ...} naming
    days_threshold if it isn't a positive integer.
    """
    if days_threshold is not None and days_threshold <= 0:
        return validation_error(
            "days_threshold",
            f"days_threshold must be a positive integer, got {days_threshold}.",
        )
    try:
        resolve_timezone(timezone)
    except ExpiryInputError as exc:
        return validation_error("timezone", str(exc))
    try:
        db = get_pantry_db()
        items = await _flag_expiring(days_threshold=days_threshold, pantry_db=db, timezone=timezone)
        return expiring_items_to_dict(items)
    except Exception:
        logger.error("flag_expiring_failed", exc_info=True, days_threshold=days_threshold)
        return internal_error()


@mcp.tool
async def create_grocery_list(
    missing_by_recipe: list[RecipeMissingIngredients], persist: bool = True
) -> dict[str, Any]:
    """Builds one deduplicated, store-organized grocery list from every
    recipe's missing ingredients, and persists it as the new active
    list. Call this after match_ingredients (from the recipe-engine
    server) has identified what one or more recipes are missing.

    missing_by_recipe is a list, one entry per recipe, each shaped as:
        {
          "recipe_id": "abc123",
          "recipe_name": "Chicken Stir Fry",
          "missing_ingredients": [
            {"name": "soy sauce", "quantity": 2, "unit": "tbsp", "importance": "critical"},
            {"name": "garlic", "quantity": null, "unit": null, "importance": "optional"}
          ]
        }
    quantity/unit may be null when unknown; importance is one of
    "critical", "important", "optional". An ingredient the pantry
    already covers by a substitute or a less specific item can be
    included with "covered_note" (a sentence saying what covers it): it
    stays on the list, with that note, instead of being left off.
    An entry may carry "day" (YYYY-MM-DD) when the list belongs to a dated plan: each item then reports
    "needed_on", the days it serves. persist=false returns the list without saving it, so it does not
    replace the active list.
    Include an entry per recipe
    that has any missing ingredients — the same ingredient appearing
    under multiple recipes is automatically combined into one line.

    Returns {"id", "status", "created_at", "sections": [{"section",
    "items": [{"name", "quantities": [{"quantity", "unit"}, ...],
    "needed_for": [recipe names], "importance", "section", "is_staple",
    "verify_note", "covered_note", "checked"}, ...]}, ...]}. is_staple/verify_note flag
    common items (salt, oil, flour, ...) a kitchen usually already has —
    these still appear on the list to verify, not silently dropped.
    Quantities only combine when their units match; mismatched units
    (e.g. 2 cloves vs. 1 head) stay as separate entries on the same
    line rather than being guessed at.
    """
    try:
        db = get_pantry_db()
        result = await _create_grocery_list(missing_by_recipe, pantry_db=db, persist=persist)
        return grocery_list_to_dict(result)
    except Exception:
        logger.error("create_grocery_list_failed", exc_info=True, recipe_count=len(missing_by_recipe))
        return internal_error()


@mcp.tool
async def get_grocery_list(list_id: int | None = None) -> dict[str, Any]:
    """Fetches one grocery list. Omit list_id to get the most recently
    created active list — use this form for "what's on my grocery list"
    style questions. Pass a specific list_id to fetch a particular past
    list.

    Returns the same shape as create_grocery_list: {"id", "status",
    "created_at", "sections": [...]}.

    Returns a structured {"error": "not_found", ...} result, not an
    exception, if list_id doesn't match any list, or if list_id is
    omitted and no active list currently exists.
    """
    try:
        db = get_pantry_db()
        result = await _get_grocery_list(list_id=list_id, pantry_db=db)
        if result is None:
            list_ref = str(list_id) if list_id is not None else "(most recent active)"
            return not_found_error("grocery_list", list_ref)
        return grocery_list_to_dict(result)
    except Exception:
        logger.error("get_grocery_list_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def set_plan_grocery_list(
    plan: GroceryPlanInfo,
    sections: list[GroceryListSection],
    checked_names: list[str] | None = None,
    evaluated_at: str | None = None,
) -> dict[str, Any]:
    """Makes a confirmed meal plan's shopping list THE active grocery list.

    plan says which plan it is (plan_id, first and last date, day_count, recipe names); sections is the plan's
    own list as the meal planner built it. Called again with the same plan_id it updates the list in place and
    every item still on it keeps its tick. Any other active list is marked replaced (kept, not deleted); a new
    list starts with checked_names ticked.

    evaluated_at is when the sections were worked out (UTC, ISO), if known: it lets the list tell a purchase
    the sections already count from one they do not.

    Returns the list in the same shape as get_grocery_list, with "plan" set.
    """
    try:
        db = get_pantry_db()
        result = await _save_plan_grocery_list(
            plan, sections, checked_names or [], pantry_db=db, evaluated_at=evaluated_at
        )
        return grocery_list_to_dict(result)
    except Exception:
        logger.error("set_plan_grocery_list_failed", exc_info=True, plan_id=plan.plan_id)
        return internal_error()


@mcp.tool
async def set_grocery_item_checked(list_id: int, item_name: str, checked: bool = True) -> dict[str, Any]:
    """Ticks (or unticks) one item on one grocery list, saved with the list. An item_name not on the list
    changes nothing. Returns the updated list, or a not_found error when list_id matches no list."""
    try:
        db = get_pantry_db()
        result = await _set_grocery_item_checked(list_id, item_name, checked, pantry_db=db)
        if result is None:
            return not_found_error("grocery_list", str(list_id))
        return grocery_list_to_dict(result)
    except Exception:
        logger.error("set_grocery_item_checked_failed", exc_info=True, list_id=list_id)
        return internal_error()


def _grocery_edit_error(exc: PantryEditError) -> dict[str, Any]:
    if exc.code == "not_found":
        return not_found_error("grocery_item", exc.parameter or "item")
    if exc.code == "conflict":
        return conflict_error(exc.message)
    return validation_error(exc.parameter or "item", exc.message)


@mcp.tool
async def add_grocery_item(
    name: str, quantity: float | None = None, unit: str | None = None
) -> dict[str, Any]:
    """Adds one item by hand to the active grocery list (starting a list if there is none). The store section
    is worked out from the name the way the pantry works out an item's category; quantity and unit are
    optional. A name already on the list is a conflict. The item is marked manual: a meal plan replacing or
    editing the list keeps it. Returns the whole list, same shape as get_grocery_list."""
    try:
        return grocery_list_to_dict(await _add_grocery_item(name, quantity, unit, pantry_db=get_pantry_db()))
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("add_grocery_item_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def edit_grocery_item(list_id: int, item_name: str, changes: dict[str, Any]) -> dict[str, Any]:
    """Changes one item on a grocery list. changes may hold name, quantity and/or unit; a key present with
    null clears that field. The item becomes manual (a plan will not overwrite it) and moves to the right
    section if a rename changes it. Returns the whole list."""
    try:
        result = await _edit_grocery_item(list_id, item_name, changes, pantry_db=get_pantry_db())
        return grocery_list_to_dict(result)
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("edit_grocery_item_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def remove_grocery_items(
    list_id: int, item_names: list[str] | None = None, checked_only: bool = False
) -> dict[str, Any]:
    """Removes the named items from a grocery list, or every ticked item with checked_only. Returns
    {"list": the whole list, "removed": the items exactly as they were}: pass "removed" to
    restore_grocery_items to undo."""
    try:
        saved, gone = await _remove_grocery_items(
            list_id, item_names, checked_only, pantry_db=get_pantry_db()
        )
        return {
            "list": grocery_list_to_dict(saved),
            "removed": [item.model_dump(mode="json") for item in gone],
        }
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("remove_grocery_items_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def restore_grocery_items(list_id: int, items: list[GroceryListItem]) -> dict[str, Any]:
    """Puts removed items back on a grocery list, with their tick and section as they were (the undo of
    remove_grocery_items). An item already back on the list is left alone. Returns the whole list."""
    try:
        return grocery_list_to_dict(await _restore_grocery_items(list_id, items, pantry_db=get_pantry_db()))
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("restore_grocery_items_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def get_grocery_suggestions(timezone: str | None = None) -> dict[str, Any]:
    """The pantry items the user will probably need to buy again: a container nearly empty (15% or less),
    or an item expired or close to expiry. One entry per item with its reasons. Items already on the grocery
    list and ones the user dismissed are left out.
    Returns {"suggestions": [{"name", "reasons": [{"kind", "text"}]}]}."""
    try:
        resolve_timezone(timezone)
    except ExpiryInputError as exc:
        return validation_error("timezone", str(exc))
    try:
        found = await _grocery_suggestions(pantry_db=get_pantry_db(), timezone=timezone)
        return {"suggestions": [s.model_dump(mode="json") for s in found]}
    except Exception:
        logger.error("get_grocery_suggestions_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def dismiss_grocery_suggestions(names: list[str]) -> dict[str, Any]:
    """Records "not now" for these suggested items. The dismissal lasts while the item still qualifies and
    is dropped when it stops (restocked, used up), so it can be offered again the next time.
    Returns {"dismissed": n}."""
    try:
        return {"dismissed": await _dismiss_suggestions(names, pantry_db=get_pantry_db())}
    except Exception:
        logger.error("dismiss_grocery_suggestions_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def stock_grocery_items(
    list_id: int, items: list[ConfirmItem], timezone: str | None = None
) -> dict[str, Any]:
    """Adds bought grocery lines to the pantry, through the same path as every other add
    (confirm_pantry_items): a name already in the pantry gets the quantity added (mode "add") or set (mode
    "replace"), a unit that does not match what the pantry counts it in is refused for that item alone, and
    nothing is converted. Written lines are marked stocked.
    Returns {"list", "outcomes", "skipped"} (skipped: lines already added earlier)."""
    try:
        saved, result, skipped = await _stock_grocery_items(
            list_id, items, pantry_db=get_pantry_db(), timezone=timezone
        )
        return {
            "list": grocery_list_to_dict(saved),
            "outcomes": [o.model_dump(mode="json") for o in result.outcomes],
            "skipped": skipped,
        }
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("stock_grocery_items_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def match_grocery_lines(list_id: int, names: list[str]) -> dict[str, Any]:
    """Read only: which lines of this grocery list each name matches (the name as the pantry would store it).
    Returns {"matches": [{"name", "line", "quantity_text"}, ...]}; line is null when nothing on the list
    matches."""
    try:
        return {"matches": await _match_list_lines(list_id, names, pantry_db=get_pantry_db())}
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("match_grocery_lines_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def mark_grocery_bought(list_id: int, names: list[str]) -> dict[str, Any]:
    """Takes these lines off the list as bought, WITHOUT adding anything to the pantry (the items are already
    there). Only at the user's say-so. Returns {"list", "bought", "not_on_list"}."""
    try:
        saved, bought, missing = await _mark_lines_bought(list_id, names, pantry_db=get_pantry_db())
        return {"list": grocery_list_to_dict(saved), "bought": bought, "not_on_list": missing}
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("mark_grocery_bought_failed", exc_info=True, list_id=list_id)
        return internal_error()


@mcp.tool
async def keep_recommendation(
    info: KeptRecommendation, sections: list[GroceryListSection], replace: bool = False
) -> dict[str, Any]:
    """Keeps a recommendation: records it as the one the user is working toward and adds its missing items
    (sections, the recommendation's own grocery list) to the active grocery list, tagged for_kept. A confirmed
    meal plan keeps owning the list; the items join it. Another kept recommendation is a conflict unless
    replace is true (its unbought items then leave the list). Returns {"kept", "list"}."""
    try:
        saved, kept = await _keep_recommendation(info, sections, replace, pantry_db=get_pantry_db())
        return {"kept": kept.model_dump(mode="json"), "list": grocery_list_to_dict(saved)}
    except PantryEditError as exc:
        return _grocery_edit_error(exc)
    except Exception:
        logger.error("keep_recommendation_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def get_kept_recommendation() -> dict[str, Any]:
    """The recommendation being worked toward, or {"kept": null}."""
    try:
        kept = await _get_kept(get_pantry_db())
        return {"kept": kept.model_dump(mode="json") if kept else None}
    except Exception:
        logger.error("get_kept_recommendation_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def drop_kept_recommendation(remove_unbought: bool = True) -> dict[str, Any]:
    """Drops the kept recommendation on purpose. Its items nothing was bought for leave the list (returned as
    "removed"); bought ones stay. Returns {"list", "removed"}."""
    try:
        saved, gone = await _drop_kept(remove_unbought, pantry_db=get_pantry_db())
        return {
            "list": grocery_list_to_dict(saved) if saved else None,
            "removed": [i.model_dump(mode="json") for i in gone],
        }
    except Exception:
        logger.error("drop_kept_recommendation_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def finish_kept_recommendation() -> dict[str, Any]:
    """The kept recipe was cooked: the commitment is done. Its lines stay on the list, no longer its own."""
    try:
        saved = await _finish_kept(pantry_db=get_pantry_db())
        return {"list": grocery_list_to_dict(saved) if saved else None}
    except Exception:
        logger.error("finish_kept_recommendation_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def log_waste(item_name: str, quantity_wasted: float, unit: str | None, reason: str) -> dict[str, Any]:
    """Logs one instance of item_name being thrown out and DEDUCTS
    quantity_wasted from the pantry in the same call — a user throwing
    something out has already lost it, so there is no separate "now
    remove it" step; this tool already calls remove_items internally
    (the exact same clamped-removal logic, writing the same
    consumption_log entry any other removal would).

    reason must be one of "expired", "spoiled", "didn_t_like",
    "too_much".

    Once this item has been logged as wasted settings.waste_insight_
    threshold times or more (all-time, not just recently), the result's
    own "insight" field carries a specific, data-derived sentence
    naming the item, the count, and the dominant reason (e.g. "You've
    thrown away spinach 4 times, all expired — consider buying smaller
    amounts or keeping extra in the freezer.") — null until that
    threshold is actually reached.

    Returns {"id", "item_name", "canonical_name", "quantity_wasted",
    "unit", "reason", "logged_at", "removal": {"name", "canonical_name",
    "found", "quantity_requested", "quantity_removed",
    "quantity_remaining", "discrepancy", "deleted"}, "insight"}.

    Returns a structured {"error": "validation_error", ...} naming the
    accepted reason values if reason isn't one of them.
    """
    if reason not in _WASTE_REASONS:
        return validation_error(
            "reason", f"{reason!r} is not a recognized waste reason.", accepted=list(_WASTE_REASONS)
        )
    try:
        db = get_pantry_db()
        result = await _log_waste(item_name, quantity_wasted, unit, reason, pantry_db=db)
        return waste_log_result_to_dict(result)
    except InvalidWasteReasonError:
        # Defensive: _WASTE_REASONS is derived from the exact same
        # WasteReason Literal log_waste itself validates against, so
        # this should be unreachable given the check above — kept as a
        # real translated error rather than an uncaught 500 in case the
        # two ever drift.
        return validation_error(
            "reason", f"{reason!r} is not a recognized waste reason.", accepted=list(_WASTE_REASONS)
        )
    except Exception:
        logger.error("log_waste_failed", exc_info=True, item_name=item_name)
        return internal_error()


@mcp.tool
async def get_waste_stats(time_range: str) -> dict[str, Any]:
    """Returns waste statistics for time_range ("this_week",
    "this_month", or "all_time"): total_items_wasted (a count of
    logged waste events in the window, not a quantity sum — quantities
    can be in incompatible units), most_wasted (ranked by count within
    the window, each with its dominant reason), trend (the window's
    count against the immediately preceding equivalent period — null
    change_pct with an explanatory message when either period has too
    few entries to compare meaningfully, or for "all_time", which has
    no previous period at all), and active_insights (every item
    currently at or above the insight threshold, ALWAYS computed
    all-time regardless of time_range — an insight is a standing
    behavioral flag, not something that resets just because a narrower
    window was requested).

    Returns a structured {"error": "validation_error", ...} naming the
    accepted time_range values if it isn't one of them.
    """
    if time_range not in _WASTE_TIME_RANGES:
        return validation_error(
            "time_range",
            f"{time_range!r} is not a recognized time_range.",
            accepted=list(_WASTE_TIME_RANGES),
        )
    try:
        db = get_pantry_db()
        result = await _get_waste_stats(time_range, pantry_db=db)  # type: ignore[arg-type]
        return waste_stats_to_dict(result)
    except Exception:
        logger.error("get_waste_stats_failed", exc_info=True, time_range=time_range)
        return internal_error()


@mcp.tool
async def edit_pantry_item(
    item_id: int, changes: dict[str, Any], timezone: str | None = None
) -> dict[str, Any]:
    """Edits one pantry row by its id, setting ABSOLUTE values (unlike update_pantry, which adds a quantity).

    changes may hold any of "name", "quantity", "unit", "category" and only the keys present are changed;
    quantity may be null for "unknown".

    Expiry: {"expiry_date": "YYYY-MM-DD"} records the date printed on the pack. {"manufactured_date",
    "duration_value", "duration_unit" (days|weeks|months|years)} records when it was made and how long it
    lasts, and the expiry is computed from them. {"expiry_date": null} returns the item to the shelf-life
    estimate. timezone (an IANA name; omit for UTC) decides what "today" is.

    Amount: {"package_amount": n, "package_unit": "g"|"ml"} is the size of ONE container. On an item with no
    amount it starts tracking, with full containers; on an item that already has one it changes the size and
    leaves what is left alone (add "remaining_amount" to change that). null stops tracking.

    A new name is canonicalised exactly as a photo's would be (so "meat look like ham or pork" renamed to
    "pork" is pork to the matcher, the shelf-life table and the category rules), the category is re-derived
    from it unless one is given, and the shelf life re-estimated. Renaming to a name another row already has
    MERGES the two rows; if both have a quantity in different units that is a conflict and nothing changes.

    Returns {"action": "updated"|"merged"|"unchanged", "previous_name", "typed_name", "name",
    "merged_into_id", "item": {...the row as get_pantry returns it...}}, or a structured not_found,
    validation_error (naming the field) or conflict error.
    """
    try:
        db = get_pantry_db()
        result = await _edit_pantry_item(item_id, changes, pantry_db=db, timezone=timezone)
        return result.model_dump(mode="json")
    except PantryEditError as exc:
        if exc.code == "not_found":
            return not_found_error("pantry_item", str(item_id))
        if exc.code == "conflict":
            return conflict_error(exc.message)
        return validation_error(exc.parameter or "changes", exc.message)
    except Exception:
        logger.error("edit_pantry_item_failed", exc_info=True, item_id=item_id)
        return internal_error()


@mcp.tool
async def delete_pantry_items(item_ids: list[int]) -> dict[str, Any]:
    """Deletes pantry rows by id, each independently, and reports every row's outcome.

    Unlike remove_items this needs no quantity, so a row whose quantity is unknown deletes like any other, and
    it is a correction (a wrongly identified item), not consumption, so it writes nothing to consumption_log.

    Returns {"outcomes": [{"id", "name", "status": "deleted"|"not_found"|"failed", "error"}...],
    "deleted_count", "not_found_count", "failed_count"}. A partial failure is possible and is reported
    per id, never hidden.
    """
    if not item_ids:
        return validation_error("item_ids", "Give at least one id.")
    try:
        db = get_pantry_db()
        return (await _delete_items_by_id(item_ids, pantry_db=db)).model_dump(mode="json")
    except Exception:
        logger.error("delete_pantry_items_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def list_pantry_aliases() -> dict[str, Any]:
    """Lists the corrections this installation remembers for hedged photo readings.

    Each is {"vision_key", "vision_text", "name", "updated_at"}: when vision writes `vision_text`, the pantry
    says `name` instead. Created by renaming a hedged item; they never affect recipe matching.
    """
    try:
        aliases = await _aliases.list_aliases(get_pantry_db())
        return {"aliases": [a.model_dump(mode="json") for a in aliases]}
    except Exception:
        logger.error("list_pantry_aliases_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def forget_pantry_alias(vision_key: str) -> dict[str, Any]:
    """Forgets one remembered correction, so the next photo shows what vision wrote again.

    Returns {"forgotten": true|false}; false means there was no such correction.
    """
    try:
        return {"forgotten": await _aliases.forget_alias(get_pantry_db(), vision_key)}
    except Exception:
        logger.error("forget_pantry_alias_failed", exc_info=True)
        return internal_error()


@mcp.tool
async def confirm_pantry_items(items: list[ConfirmItem], timezone: str | None = None) -> dict[str, Any]:
    """Writes groceries the user has reviewed and confirmed, each independently, and reports each one's
        outcome.

    This is the confirmed counterpart of update_pantry. update_pantry merges whatever a photo showed,
        unreviewed (the Home page). This tool is for items a person has just checked and corrected: each
        item carries name, quantity, unit, category and optional expiry fields, and "mode": "add" (the
        default: the quantity is ADDED to what is already in the pantry, because what was just bought
        comes on top of what is there) or "replace" (the quantity is SET to exactly this, for correcting
        a count). Expiry is either "expiry_date" (the date printed on the pack) or "manufactured_date"
        with "duration_value" and "duration_unit".

    Returns {"outcomes": [{"name", "stored_name", "status": "added"|"increased"|"replaced"|"failed",
        "quantity_after", "error"}...], "added_count", "increased_count", "replaced_count",
        "failed_count"}. An item that cannot be written (for example a unit that conflicts with the one
        stored) fails alone and says why; the others are still written. Returns a structured
        validation_error for an unusable timezone or more than 100 items.
    """
    try:
        db = get_pantry_db()
        result = await _confirm_items(items, pantry_db=db, timezone=timezone)
        return result.model_dump(mode="json")
    except PantryEditError as exc:
        return validation_error(exc.parameter or "items", exc.message)
    except Exception:
        logger.error("confirm_pantry_items_failed", exc_info=True)
        return internal_error()
