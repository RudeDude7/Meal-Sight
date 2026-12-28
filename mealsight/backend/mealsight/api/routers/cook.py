"""POST /api/cook — the cook-confirmation flow. This is the ONLY path
in this whole API that mutates meal history and deducts from the
pantry — generate_output (agent node 9) deliberately never calls
remove_items (see its own module docstring), and log_meal itself is
documented, at the MCP layer, to fire only after cooking is actually
confirmed. This endpoint is that confirmation.

ORDERING AND PARTIAL-FAILURE BEHAVIOR (a real decision, not an
accident): log_meal runs FIRST, remove_items SECOND. There is no shared
transaction across the two servers — user_intelligence and
pantry_manager are separate SQLite databases behind separate MCP
subprocesses — so a failure between the two calls is a real
possibility this endpoint has to have an opinion about, not paper over.

Reasoning: a real cooking event is the more important fact to never
lose. meal_history feeds cuisine_preferences, protein_preference, and
check_repetition — every one of those shapes FUTURE recommendations,
and there is no way to retroactively notice "a log_meal call silently
never happened" and repair it later; the gap just persists forever,
quietly, until a much later WTF moment (or never). A stale pantry, by
contrast, is a small, visible, self-correcting problem — it overstates
what's actually on hand until the user's next photo update or a manual
PATCH /api/pantry correction, or until this endpoint itself is called
again on a fresh idempotency window.

THE INCONSISTENCY THIS ACCEPTS, STATED PLAINLY: if remove_items (or the
get_pantry/match_ingredients calls that feed it) fails AFTER log_meal
has already succeeded, this endpoint still returns a 200 — the meal WAS
genuinely cooked and IS genuinely logged — with pantry_deduction_error
set to a real, specific message, and deducted left empty (or partial,
if some items were removed before a later one failed). The pantry may
then overstate what's really left until corrected. If log_meal ITSELF
fails, nothing is returned as a success at all — the whole request
raises (a real 4xx/5xx), and it's safe to retry, because nothing was
recorded and nothing was deducted.

IDEMPOTENCY (mealsight.api.idempotency, see its own module docstring
for the full reasoning): a client-supplied idempotency_key, or one
derived from recipe_id + a coarse time window when omitted. A repeat
call with the same key returns the EXACT response the first call
computed, including a partial-failure one — this endpoint never
silently retries a failed deduction under the same key, since
remove_items isn't naturally safe to call twice for the same items.

WHAT IS RECORDED AS USED: meal_history.ingredients_used. When the caller
supplies a list it is stored as given. Otherwise it is the recipe's own
name for every line the cook used from the pantry (a recipe line with a
pantry row, whether or not its quantity could be taken off: oil in a
bottle with no amount entered was still used), worked out BEFORE the meal
is logged and from the same resolution the deduction uses, so the record
and the deduction cannot disagree. None means "could not be worked out"
(the pantry or the matcher was unreachable), never "nothing was used".

INGREDIENT DERIVATION: when the caller doesn't supply ingredients_used,
this endpoint derives them itself — fresh, at cook time, from the
CURRENT pantry (get_pantry) and a fresh match_ingredients call, never
from whatever a possibly-stale earlier recommendation response said.
Whichever names are actually used (caller-supplied or derived), every
one is validated against the recipe's OWN real ingredient list (get_
recipe) before ever reaching remove_items — an ingredient the recipe
didn't call for, or one the pantry doesn't currently have, is skipped
and reported, never silently deducted or silently errored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from mealsight.agent.mcp_client import MCPClientManager, ServiceUnavailable
from mealsight.api.dependencies import IdempotencyDep, MCPManagerDep
from mealsight.api.errors import APIError
from mealsight.api.idempotency import derive_idempotency_key
from mealsight.api.mcp_proxy import unwrap_mcp_result
from mealsight.db import get_recipe_db
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.specificity import find_full_specificity_match
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.deduction import Stated, amount_to_deduct, package_draw, stated_of
from mealsight.pantry.deduction import scale_factor as servings_scale
from mealsight.pantry.limits import MAX_SERVINGS_MADE
from mealsight.pantry.unit_compat import units_comparable
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.api.cook")

router = APIRouter(prefix="/api/cook", tags=["cook"])


class CookRequest(BaseModel):
    recipe_id: str
    servings_made: int
    ingredients_used: list[str] | None = None
    rating: int | None = None
    idempotency_key: str | None = None


def _validate_request(body: CookRequest) -> None:
    if not 1 <= body.servings_made <= MAX_SERVINGS_MADE:
        raise APIError(
            400,
            "invalid_servings",
            f"servings_made must be a whole number from 1 to {MAX_SERVINGS_MADE}: that is how many portions "
            "you made.",
        )
    if body.rating is not None and not (1 <= body.rating <= 5):
        raise APIError(400, "invalid_rating", "rating must be an integer from 1 to 5.")


async def _candidate_ingredient_names(
    manager: MCPClientManager, body: CookRequest, pantry_items: list[dict[str, Any]]
) -> list[tuple[str, str | None]]:
    """(name, the recipe's own spelling of that line when the match knows it). A name the caller supplied
    has no recipe spelling; a matched one carries it, so the exact recipe line is found even when
    the matcher's canonical name ("all purpose flour") differs from what the recipe prints
    ("Flour").
    """
    if body.ingredients_used:
        return [(name, None) for name in body.ingredients_used]
    match_result = unwrap_mcp_result(
        await manager.call_tool(
            "recipe_engine",
            "match_ingredients",
            {
                "recipe_id": body.recipe_id,
                "available_ingredients": [item["name"] for item in pantry_items],
            },
        )
    )
    return [
        (item["name"], item.get("recipe_name"))
        for item in match_result.get("matched_items", [])
        if item.get("name")
    ]


# Containers that hold liquids: the size of one is more likely in ml than in g.
_LIQUID_CONTAINERS = frozenset({"bottle", "carton", "jug", "pint", "litre", "liter"})


def _size_unit_that_would_work(
    pantry_item: dict[str, Any],
    amount: float,
    recipe_ingredient: dict[str, Any],
    canonical: str,
    stated: Stated | None,
) -> tuple[str, list[str]] | None:
    """(the unit to suggest, every unit that would work), each "g" or "ml", when giving this row a container
    amount would let the line come off it; None when it would not.

    A row with no amount, a quantity and an id can be asked for one. It is only worth asking when the recipe's
    amount can be turned into that unit (flour in cups needs a density; "1 tin" needs its stated weight),
    otherwise the answer would just move the line from "no size" to "cannot convert". When both would do, the
    container decides: a bottle or a carton is read in ml, a bag or a jar in g."""
    if pantry_item.get("package_amount") is not None or pantry_item.get("quantity") is None:
        return None
    if pantry_item.get("id") is None:
        return None
    text = f"{recipe_ingredient['name']} {recipe_ingredient.get('raw_measure') or ''}"
    works = [
        unit
        for unit in ("g", "ml")
        if package_draw(amount, recipe_ingredient.get("unit"), canonical, unit, text=text, stated=stated)
        is not None
    ]
    if not works:
        return None
    if len(works) == 2 and str(pantry_item.get("unit") or "").lower() in _LIQUID_CONTAINERS:
        return "ml", works
    return works[0], works


@dataclass
class _DeductionPlan:
    """What a cook will draw from the pantry, decided BEFORE anything is written. `used` is the recipe's own
    spelling of every line that is on the recipe AND has a pantry row (whether or not its quantity could be
    taken off: a bottle of oil with no amount entered was still used); None when the plan could not be made
    (the pantry or the matcher was unreachable), which is different from [] (nothing matched)."""

    to_remove: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    used: list[str] | None = None
    error: str | None = None
    canonical: Callable[[str], str] = normalize_ingredient
    pantry_by_name: dict[str, dict[str, Any]] = field(default_factory=dict)
    pantry_unit_by_name: dict[str, Any] = field(default_factory=dict)
    # Lines taken off as a whole one that the recipe wanted part of (half an egg): canonical name -> what the
    # recipe said, so the receipt can say why one came off.
    rounded_from: dict[str, float] = field(default_factory=dict)
    # Lines taken off a tracked container by a typical size (one onion = 110 g): the receipt says "about".
    approximate: set[str] = field(default_factory=set)


async def _plan_deduction(
    manager: MCPClientManager, body: CookRequest, recipe: dict[str, Any]
) -> _DeductionPlan:
    """Resolves, from the CURRENT pantry and a fresh match, which lines of the recipe the cook uses and
    what to take off each. Never raises: a failure is returned in `error` and the cook still goes on to
    log the meal (see this module's own docstring on why log_meal must not wait for the pantry)."""
    plan = _DeductionPlan()
    skipped = plan.skipped
    used: list[str] = []
    try:
        pantry = unwrap_mcp_result(await manager.call_tool("pantry_manager", "get_pantry", {}))
        pantry_items = pantry.get("items", [])
        synonyms = await load_synonym_map(get_recipe_db())

        def canonical(name: str) -> str:
            """The matcher's own canonicalisation, so a line that MATCHED can also be deducted: "Flour" in a
            recipe and "all purpose flour" in the pantry are one ingredient here, as they are there."""
            return resolve_canonical(normalize_ingredient(name), synonyms)

        pantry_by_name = {canonical(item["name"]): item for item in pantry_items if item.get("name")}

        candidate_names = await _candidate_ingredient_names(manager, body, pantry_items)

        recipe_lines = [ing for ing in recipe.get("ingredients", []) if ing.get("name")]
        recipe_index = {canonical(ingredient["name"]): ingredient for ingredient in recipe_lines}
        # By the recipe's own spelling too: it picks the exact line the sufficiency display checked.
        recipe_by_spelling = {
            normalize_ingredient(ingredient["name"]): ingredient for ingredient in recipe_lines
        }
        # The same scaling the sufficiency display uses (mealsight.pantry.sufficiency), so a line shown as
        # enough cannot come up short here.
        scale_factor = servings_scale(body.servings_made, recipe.get("servings_base"))

        pantry_unit_by_name = {key: item.get("unit") for key, item in pantry_by_name.items()}
        to_remove: list[dict[str, Any]] = []
        for name, spelling in candidate_names:
            key = canonical(name)
            recipe_ingredient = (
                recipe_by_spelling.get(normalize_ingredient(spelling)) if spelling else None
            ) or recipe_index.get(key)
            if recipe_ingredient is None:
                # Never deduct something the recipe did not use.
                skipped.append({"name": name, "reason": "not_in_recipe"})
                continue
            # The pantry row the match used: the exact ingredient, else a more specific one ("chicken thigh"
            # for a recipe that says "chicken"), the same rule the matcher applies.
            row_key = (
                key if key in pantry_by_name else find_full_specificity_match(key, frozenset(pantry_by_name))
            )
            if row_key is None:
                # Never deduct an item the pantry does not have.
                skipped.append({"name": name, "reason": "not_in_pantry"})
                continue
            if recipe_ingredient["name"] not in used:
                used.append(recipe_ingredient["name"])
            quantity = recipe_ingredient.get("quantity")
            if quantity is None:
                skipped.append({"name": name, "reason": "quantity_unknown"})
                continue
            # The one definition of what a line takes (pantry.deduction), shared with the sufficiency check
            # that said whether the pantry holds it: `needed` is what the recipe says, `amount.amount` what
            # comes off.
            amount = amount_to_deduct(
                quantity,
                scale_factor,
                canonical=key,
                raw_name=str(recipe_ingredient["name"]),
                unit=recipe_ingredient.get("unit"),
            )
            needed = amount.exact
            pantry_item = pantry_by_name[row_key]
            # What remove_items is told to take from: the recipe's spelling when it IS the pantry's
            # ingredient, the pantry row's own name when the match was to a more specific one.
            target_name = recipe_ingredient["name"] if row_key == key else pantry_item["name"]
            if pantry_item.get("package_amount") is not None:
                # A packaged item with a stated amount: draw from what is left, in grams or millilitres.
                package_unit = pantry_item["package_unit"]
                recipe_name_ = target_name
                draw = package_draw(
                    amount.amount,
                    recipe_ingredient.get("unit"),
                    key,
                    package_unit,
                    text=f"{recipe_ingredient['name']} {recipe_ingredient.get('raw_measure') or ''}",
                    stated=stated_of(recipe_ingredient),
                )
                if draw is None:
                    # No honest conversion (no density held for this ingredient, or a unit that is not a
                    # weight or volume): leave the amount alone and say so.
                    skipped.append(
                        {
                            "name": name,
                            "reason": "cannot_convert",
                            "recipe_quantity": needed,
                            "recipe_unit": recipe_ingredient.get("unit"),
                            "pantry_quantity": pantry_item.get("remaining_amount"),
                            "pantry_unit": package_unit,
                        }
                    )
                    continue
                to_remove.append(
                    {
                        "name": recipe_name_,
                        "quantity_used": 0.0,
                        "amount_used": round(draw.amount, 2),
                        "amount_unit": package_unit,
                    }
                )
                if draw.approximate:
                    plan.approximate.add(canonical(recipe_name_))
                continue
            if not units_comparable(recipe_ingredient.get("unit"), pantry_item.get("unit")):
                # "1 cup" against "2 jar" is not a subtraction anyone can do: leave the pantry as it is
                # and say so, rather than removing a number that means something else.
                skip: dict[str, Any] = {
                    "name": name,
                    "reason": "unit_mismatch",
                    "recipe_quantity": needed,
                    "recipe_unit": recipe_ingredient.get("unit"),
                    "pantry_quantity": pantry_item.get("quantity"),
                    "pantry_unit": pantry_item.get("unit"),
                }
                # The row has no container amount. If knowing it WOULD let this line come off, say which row
                # and in what unit the size is most likely to be, so the receipt can ask for it right there.
                size = _size_unit_that_would_work(
                    pantry_item, amount.amount, recipe_ingredient, key, stated_of(recipe_ingredient)
                )
                if size is not None:
                    skip.update(
                        pantry_item_id=pantry_item["id"],
                        pantry_name=pantry_item["name"],
                        size_unit=size[0],
                        size_units=size[1],
                    )
                skipped.append(skip)
                continue
            # Exactly what the recipe used, a countable item included: a quarter of a tomato is a quarter, so
            # four single-serving cooks consume one tomato, not four. (The shopping list rounds UP; this not.)
            to_remove.append({"name": target_name, "quantity_used": amount.amount})
            if amount.rounded_up:
                plan.rounded_from[canonical(target_name)] = amount.exact

        plan.to_remove = to_remove
        plan.used = used
        plan.canonical = canonical
        plan.pantry_by_name = pantry_by_name
        plan.pantry_unit_by_name = pantry_unit_by_name
    except (APIError, ServiceUnavailable) as exc:
        plan.error = exc.message if isinstance(exc, APIError) else str(exc)
        plan.used = None
        logger.error("cook_pantry_plan_failed", recipe_id=body.recipe_id, error=plan.error)
    return plan


async def _apply_deduction(
    manager: MCPClientManager, plan: _DeductionPlan, recipe_name: str, recipe_id: str
) -> tuple[list[dict[str, Any]], str | None]:
    """Returns (deducted, error). Never raises (see _plan_deduction): log_meal has already succeeded."""
    deducted: list[dict[str, Any]] = []
    if plan.error is not None:
        return deducted, plan.error
    canonical, pantry_by_name = plan.canonical, plan.pantry_by_name
    pantry_unit_by_name, to_remove = plan.pantry_unit_by_name, plan.to_remove
    try:
        if to_remove:
            removal = unwrap_mcp_result(
                await manager.call_tool(
                    "pantry_manager",
                    "remove_items",
                    {"items": to_remove, "recipe_name": recipe_name},
                )
            )
            for detail in removal.get("details", []):
                detail_key = canonical(detail.get("name") or "")
                if detail.get("amount_unit"):
                    taken = detail.get("amount_removed", 0.0)
                    left = detail.get("amount_remaining", 0.0)
                    deducted.append(
                        {
                            "name": detail.get("name"),
                            "before": round(left + taken, 2),
                            "after": round(left, 2),
                            "quantity_removed": round(taken, 2),
                            "quantity_requested": detail.get("amount_requested", taken),
                            "short_by": round(detail.get("discrepancy", 0.0), 2),
                            "unit": detail["amount_unit"],
                            "containers_left": detail.get("quantity_remaining"),
                            "approximate": detail_key in plan.approximate,
                            "container_unit": pantry_by_name.get(detail_key, {}).get("unit"),
                        }
                    )
                    continue
                quantity_removed = detail.get("quantity_removed", 0.0)
                quantity_remaining = detail.get("quantity_remaining", 0.0)
                # What the row held. Not remaining + removed: a countable tail swept under the floor reports 0
                # remaining, and 0.3 -> "none left" must not read as 0.25 -> "none left".
                held = pantry_by_name.get(detail_key, {}).get("quantity")
                before = (
                    float(held) if isinstance(held, int | float) else quantity_remaining + quantity_removed
                )
                deducted.append(
                    {
                        "name": detail.get("name"),
                        "before": round(before, 4),
                        "after": quantity_remaining,
                        "quantity_removed": quantity_removed,
                        "quantity_requested": detail.get("quantity_requested", quantity_removed),
                        "short_by": detail.get("discrepancy", 0.0),
                        "unit": pantry_unit_by_name.get(canonical(detail.get("name") or "")),
                        # The row was used up (nothing left, or under the floor for a countable item).
                        "used_up": bool(detail.get("deleted")),
                        # Set when the recipe wanted part of something that is not divided (half an egg): the
                        # amount it said, while quantity_removed is the whole one that came off.
                        "needed_exactly": plan.rounded_from.get(detail_key),
                        "approximate": detail_key in plan.approximate,
                    }
                )
        return deducted, None
    except (APIError, ServiceUnavailable) as exc:
        # The meal is already logged: report this in the response, never raise (see the module docstring).
        message = exc.message if isinstance(exc, APIError) else str(exc)
        logger.error("cook_pantry_deduction_failed", recipe_id=recipe_id, error=message)
        return deducted, message


async def _perform_cook(manager: MCPClientManager, body: CookRequest) -> dict[str, Any]:
    recipe = unwrap_mcp_result(
        await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": body.recipe_id})
    )
    recipe_name = recipe.get("name", body.recipe_id)

    preferences_before = None
    if body.rating is not None:
        preferences_before = unwrap_mcp_result(
            await manager.call_tool("user_intelligence", "get_user_profile", {})
        )

    # What the cook uses from the pantry is worked out BEFORE the meal is logged, because the meal record
    # carries it (ingredients_used is the only audit trail of what a cook consumed). Planning writes nothing,
    # and never raises: if it fails the meal is logged with the field unknown (None) and the failure is
    # reported below as pantry_deduction_error, exactly as a failed deduction always was.
    plan = await _plan_deduction(manager, body, recipe)
    ingredients_used = body.ingredients_used if body.ingredients_used is not None else plan.used

    # log_meal FIRST — see this module's own docstring for why.
    meal = unwrap_mcp_result(
        await manager.call_tool(
            "user_intelligence",
            "log_meal",
            {
                "recipe_id": body.recipe_id,
                "recipe_name": recipe_name,
                "cuisine": recipe.get("cuisine"),
                "meal_type": recipe.get("meal_type"),
                "date": date.today().isoformat(),
                "rating": body.rating,
                "servings_made": body.servings_made,
                "ingredients_used": ingredients_used,
                "notes": None,
            },
        )
    )

    preferences_after = None
    if body.rating is not None:
        preferences_after = unwrap_mcp_result(
            await manager.call_tool("user_intelligence", "get_user_profile", {})
        )

    # remove_items SECOND — its own failure never loses the meal record above.
    deducted, pantry_deduction_error = await _apply_deduction(manager, plan, recipe_name, body.recipe_id)
    skipped = plan.skipped

    return {
        "meal": meal,
        "deducted": deducted,
        "skipped": skipped,
        "preferences_before": preferences_before,
        "preferences_after": preferences_after,
        "pantry_deduction_error": pantry_deduction_error,
    }


@router.post("")
async def cook(body: CookRequest, manager: MCPManagerDep, idempotency: IdempotencyDep) -> dict[str, Any]:
    _validate_request(body)

    key = body.idempotency_key or derive_idempotency_key(body.recipe_id)

    async def _compute() -> dict[str, Any]:
        return await _perform_cook(manager, body)

    response, was_replayed = await idempotency.run_once(key, _compute)
    return {**response, "idempotent_replay": was_replayed}
