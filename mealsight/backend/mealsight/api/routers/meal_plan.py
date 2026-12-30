"""POST /api/meal-plan — runs mealsight.agent.meal_planner.
generate_meal_plan directly, the same shape POST /api/recommend uses
for run_recommendation: this is a real agent-layer orchestration call,
not an MCP tool proxy (there is no meal-planning MCP tool at all — see
meal_planner.py's own module docstring for why), so this router talks
to the orchestrator function directly rather than through
mcp_proxy.unwrap_mcp_result.

Reuses the app's own long-lived MCPClientManager (app.state.mcp_manager)
rather than starting a fresh one per request — the same subprocess-
startup-cost avoidance every other router in this package already
relies on.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mealsight.agent.mcp_client import optional_service_notices, raise_if_unavailable, record_failures
from mealsight.agent.meal_planner import generate_meal_plan, list_recipe_options
from mealsight.api.dependencies import MCPManagerDep
from mealsight.api.errors import APIError
from mealsight.db import get_recipe_db
from mealsight.matching.explore import ExploreContext
from mealsight.matching.unlock import minimal_unlock
from mealsight.pantry.expiry import ExpiryInputError, resolve_timezone, today_in
from mealsight.perception.dietary import normalize_dietary_restriction
from mealsight.planning import PlanConstraintsUnsatisfiable, PlanDaySpec

router = APIRouter(prefix="/api/meal-plan", tags=["meal-plan"])

MAX_PLAN_DAYS = 14
# The most recipe ids a plan request may exclude: what the page has already shown and rolled away from (up
# to ROLLED_PAST_LIMIT in frontend/src/lib/planState.ts) plus the days being replaced (at most
# MAX_PLAN_DAYS). It is sized against the recipe corpus, which was 250 recipes when this was written: the
# page can only exclude a recipe it has seen, so the limit has to be able to hold the whole corpus.
# tests/test_api/test_exclusion_limit.py fails if the corpus outgrows it, or if the page's cap and this
# limit stop agreeing, so it cannot go stale quietly.
MAX_EXCLUDED_RECIPES = 400
# How far from today a plan may start: a little back (a plan being tidied up the next morning), a
# season ahead.
START_DATE_DAYS_BACK = 30
START_DATE_DAYS_AHEAD = 90


class PlanDayBody(BaseModel):
    """What the user has settled about one day: see mealsight.planning.models.PlanDaySpec."""

    state: Literal["open", "locked", "off", "done", "leftover"] = "open"
    recipe_id: str | None = None
    recipe_name: str | None = Field(default=None, max_length=200)
    # leftover only: the earlier day this one eats from (see mealsight.planning.leftovers).
    source_index: int | None = Field(default=None, ge=0, le=MAX_PLAN_DAYS)
    # What this day was planned for (see mealsight.planning.models.PlanDaySpec); absent, the plan's servings.
    servings: int | None = Field(default=None, ge=1, le=24)
    # done only: what the day was missing when it was cooked (see PlanDaySpec.still_needed).
    still_needed: list[Annotated[str, Field(max_length=80)]] = Field(default_factory=list, max_length=100)


class SeenPlan(BaseModel):
    """A recipe an earlier plan showed the user, and the day that plan was made (the browser keeps these)."""

    recipe_id: str = Field(max_length=64)
    shown_on: date


class MealPlanRequest(BaseModel):
    days: int = Field(default=5, ge=1, le=MAX_PLAN_DAYS)
    servings: int = Field(default=2, ge=1, le=24)
    dietary_restrictions: list[str] | None = Field(default=None, max_length=30)
    max_cook_time_minutes: int | None = Field(default=None, ge=1, le=1440)
    # Hard exclusions: a recipe containing one is never planned.
    avoid_ingredients: list[str] | None = Field(default=None, max_length=30)
    # Soft: skipped while enough other recipes remain, exactly like the profile's dislikes in a
    # recommendation.
    disliked_ingredients: list[str] | None = Field(default=None, max_length=30)
    # The viewer's IANA timezone, so "today", the default start date and expiry are on the calendar the Pantry
    # page shows.
    timezone: str | None = None
    # Day 0 (default: today in `timezone`). Day i is always start_date + i days.
    start_date: date | None = None
    # One entry per day when re-planning: "locked" keeps a recipe, "off" cooks nothing, "open" is re-chosen.
    day_specs: list[PlanDayBody] | None = Field(default=None, max_length=MAX_PLAN_DAYS)
    # Recipes the open days must not choose (what a swap or re-roll is replacing).
    exclude_recipe_ids: list[str] | None = Field(default=None, max_length=MAX_EXCLUDED_RECIPES)
    # True (the default) for a new plan or a re-check: days no recipe fits come back "unfilled" in a
    # partial plan. False for a swap or re-roll, which must fail and leave the plan as it was rather
    # than punch a hole in it.
    allow_partial: bool = True
    # Recipes from plans shown recently, so the next plan varies from them (planning/variety.py).
    recently_planned: list[SeenPlan] | None = Field(default=None, max_length=120)
    # Days the user has locked: never turned into leftovers, and never offered as a leftover day.
    pinned_days: list[int] | None = Field(default=None, max_length=MAX_PLAN_DAYS)
    # A what-if, read only: evaluate as though these pantry rows were gone (the Pantry page asks before it
    # removes anything which plan days that would touch). Nothing is written.
    without_pantry_item_ids: list[int] | None = Field(default=None, max_length=500)


def _restrictions(values: list[str] | None) -> list[str]:
    """Each restriction as the planner's own spelling, or a 400: an unknown one is refused, not silently
    ignored, since quietly dropping a dietary rule is the one failure this must not have."""
    out: list[str] = []
    for raw in values or []:
        normalized = normalize_dietary_restriction(raw)
        if normalized is None:
            raise APIError(
                400, "unknown_restriction", f"{raw!r} is not a dietary restriction this planner knows."
            )
        if normalized not in out:
            out.append(normalized)
    return out


@router.post("")
async def create_meal_plan(body: MealPlanRequest, manager: MCPManagerDep) -> dict[str, Any]:
    try:
        zone = resolve_timezone(body.timezone)
    except ExpiryInputError as exc:
        raise APIError(400, "invalid_timezone", str(exc)) from exc
    today = today_in(zone)
    if body.start_date is not None and not (
        today - timedelta(days=START_DATE_DAYS_BACK)
        <= body.start_date
        <= today + timedelta(days=START_DATE_DAYS_AHEAD)
    ):
        raise APIError(
            400,
            "invalid_start_date",
            f"The start date must be within {START_DATE_DAYS_BACK} days before and {START_DATE_DAYS_AHEAD} "
            f"days after today ({today.isoformat()}).",
        )
    if body.day_specs is not None and len(body.day_specs) != body.days:
        raise APIError(400, "validation_error", f"day_specs needs one entry per day ({body.days}).")
    restrictions = _restrictions(body.dietary_restrictions)
    seen_plans: dict[str, date] = {}
    for seen in body.recently_planned or []:
        if seen.recipe_id not in seen_plans or seen.shown_on > seen_plans[seen.recipe_id]:
            seen_plans[seen.recipe_id] = seen.shown_on
    with record_failures() as failures:
        try:
            plan = await generate_meal_plan(
                days=body.days,
                servings=body.servings,
                dietary_restrictions=restrictions,
                max_cook_time_minutes=body.max_cook_time_minutes,
                avoid_ingredients=body.avoid_ingredients,
                disliked_ingredients=body.disliked_ingredients,
                start_date=body.start_date,
                day_specs=[PlanDaySpec(**spec.model_dump()) for spec in body.day_specs]
                if body.day_specs
                else None,
                exclude_recipe_ids=body.exclude_recipe_ids,
                manager=manager,
                timezone=body.timezone or None,
                today=today,
                allow_partial=body.allow_partial,
                recently_planned=seen_plans,
                pinned_days=body.pinned_days,
                without_pantry_ids=body.without_pantry_item_ids or (),
            )
        except (ValueError, PlanConstraintsUnsatisfiable) as exc:
            # An unreachable service explains the failure better than "nothing fits": say that instead.
            raise_if_unavailable(failures)
            if isinstance(exc, PlanConstraintsUnsatisfiable):
                raise APIError(
                    422,
                    "plan_unsatisfiable",
                    str(exc),
                    details={"day_index": exc.day_index, "relaxations": exc.suggestions},
                ) from exc
            raise APIError(400, "validation_error", str(exc)) from exc
        # A day whose recipe could not be fetched because the service was unreachable is NOT a removed recipe,
        # and a plan built on a service we could not reach is not a plan: refuse the whole evaluation.
        raise_if_unavailable(failures)
        notices = optional_service_notices(failures)
    if notices:
        plan["service_notices"] = notices
    context = plan.pop("readiness_context")
    readiness = plan["readiness"]
    if context["recipe_ids"]:
        unlock = await minimal_unlock(get_recipe_db(), ExploreContext(**context))
        readiness["unlock"] = unlock.model_dump(mode="json")
    return plan


class OptionsRequest(BaseModel):
    """The plan's settings, and the recipes already in the plan, for the swap picker."""

    dietary_restrictions: list[str] | None = Field(default=None, max_length=30)
    max_cook_time_minutes: int | None = Field(default=None, ge=1, le=1440)
    avoid_ingredients: list[str] | None = Field(default=None, max_length=30)
    disliked_ingredients: list[str] | None = Field(default=None, max_length=30)
    timezone: str | None = None
    exclude_recipe_ids: list[str] | None = Field(default=None, max_length=80)


@router.post("/options")
async def meal_plan_options(body: OptionsRequest, manager: MCPManagerDep) -> dict[str, Any]:
    """Every recipe eligible for a day of this plan (restrictions held, cookable first), to choose from."""
    try:
        resolve_timezone(body.timezone)
    except ExpiryInputError as exc:
        raise APIError(400, "invalid_timezone", str(exc)) from exc
    with record_failures() as failures:
        options = await list_recipe_options(
            dietary_restrictions=_restrictions(body.dietary_restrictions),
            max_cook_time_minutes=body.max_cook_time_minutes,
            avoid_ingredients=body.avoid_ingredients,
            disliked_ingredients=body.disliked_ingredients,
            exclude_recipe_ids=body.exclude_recipe_ids,
            manager=manager,
            timezone=body.timezone or None,
        )
        raise_if_unavailable(failures)
    return options
