"""generate_meal_plan — the single entry point for multi-day meal
planning, mirroring mealsight.agent.runner.run_recommendation's own
shape exactly: bind a trace id, start (or reuse) an MCPClientManager,
run to completion, return a result. Not a LangGraph node and not part
of the eleven-node recommendation pipeline — planning is a genuinely
different operation (no photo/voice/text perception, no single
LLM-judged choice among a short list) that happens to need the same
three MCP servers, so it gets its own orchestrator rather than being
bolted onto graph.py's own sequential shape.

THIS is the one place in the whole feature allowed to reach across
recipe_engine, pantry_manager, and user_intelligence — see
mealsight.planning's own package docstring for the boundary this
enforces: build_schedule (the actual scheduling algorithm) never
touches a database or an MCP client at all, only plain data this module
hands it after gathering it via the exact same tools every other agent
node already calls through MCPClientManager.call_tool.

NO NEW MCP TOOLS: every piece of data this module needs already exists
as one of the 24 tools across the three servers (search_recipes,
match_ingredients, get_recipe, scale_recipe, calculate_nutrition;
get_pantry, flag_expiring, create_grocery_list; check_repetition,
get_user_profile) — confirmed by reading every existing tool's
docstring before writing a line of this module, not assumed. That
absence of any new server-side tool is itself the evidence the
architecture constraint (cross-server composition is the agent's job,
never a single tool's) is actually satisfiable this way.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
import uuid
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any

from mealsight.agent.grocery_feed import grocery_ingredients
from mealsight.agent.mcp_client import MCPClientManager
from mealsight.agent.nodes.match_rank import recipe_rating_adjustment
from mealsight.config.settings import settings
from mealsight.matching.avoid import ingredient_hits as avoid_ingredient_hits
from mealsight.matching.cuisine import lookup_cuisine_score
from mealsight.matching.diet import split_restrictions, violated_ingredient_restrictions
from mealsight.matching.explore import fit_terms
from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.deduction import amount_to_deduct, scale_factor
from mealsight.pantry.depletion import DayRunsOut, PantryLedger, RunsOut
from mealsight.pantry.expiring import split_usable_and_waste, usable_pantry_names
from mealsight.pantry.expiry import resolve_timezone, today_in
from mealsight.pantry.sufficiency import check_sufficiency
from mealsight.perception.dietary import normalize_dietary_restriction
from mealsight.planning import (
    CoveredIngredient,
    PlanCandidate,
    PlanConstraintsUnsatisfiable,
    PlanDaySpec,
    build_schedule,
)
from mealsight.planning.leftovers import (
    leftover_options,
    move_options,
    no_move_reason,
    no_options_reason,
    resolve_leftovers,
)
from mealsight.planning.skip_days import skip_evidence
from mealsight.planning.variety import Seen, Sighting, variety_scores
from mealsight.planning.week_nutrition import EatingDay, summarize_week
from mealsight.seed.recipe_parsing import PROTEIN_TERMS
from mealsight.utils.logging import bind_trace_id, get_logger

logger = get_logger("mealsight.agent.meal_planner")

# How many recipe_engine search results become the planning candidate
# pool — generous enough that `days` picks (default 5, realistically up
# to a week or two) still have real variety to choose from without
# calling match_ingredients (one real MCP round-trip each) against the
# entire corpus. Same bounding-the-expensive-tier discipline agent/
# nodes/match_rank.py already uses for its own TOP_N_CANDIDATES_TO_MATCH.
MAX_PLANNING_CANDIDATES = 40

# The swap picker lists every recipe that is eligible for a day, not just the planning pool, so a user looking
# for one particular dish finds it. Larger than the corpus (250), so in practice nothing eligible is cut.
MAX_OPTION_CANDIDATES = 300

# Of the candidate pool, how many (by preliminary match_score) get
# check_repetition called against them — mirrors match_rank.py's own
# CHECK_REPETITION_TOP_K discipline, for the identical reason: it hits
# user_intelligence's own history store per call, so it's bounded
# separately from the (cheaper, local) match_ingredients tier.
REPETITION_CHECK_TOP_K = 20

NEUTRAL_CUISINE_SCORE = 0.5


def _protein_type(ingredient_names: list[str]) -> str | None:
    """Derives a recipe's own defining protein, the same way seed.
    recipe_parsing.assign_importances derives a CRITICAL ingredient:
    the first ingredient (in the order match_ingredients itself
    returned them) whose normalized name is a whole-word match against
    PROTEIN_TERMS. None for a recipe with no protein-forward ingredient
    at all (a vegetable/grain-forward dish) — never guessed.

    Deliberately reimplements just the whole-word check inline rather
    than importing seed.recipe_parsing's own private _matches_any_term_
    whole_word: that function is private to a module meant for one-time
    seeding scripts, and the check itself is three lines against a
    public, already-imported constant (PROTEIN_TERMS) — not worth
    crossing that module's own privacy boundary for.
    """
    for name in ingredient_names:
        normalized = normalize_ingredient(name)
        if any(re.search(rf"\b{re.escape(term)}(?:es|s)?\b", normalized) for term in PROTEIN_TERMS):
            # The matched TERM, not the ingredient's own full name, is
            # what "protein_type" means here — "chicken thighs" and
            # "chicken breast" both count as the same "chicken" for the
            # max_same_protein_per_week cap to mean anything.
            return next(
                term for term in PROTEIN_TERMS if re.search(rf"\b{re.escape(term)}(?:es|s)?\b", normalized)
            )
    return None


def _all_ingredient_names(match_data: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for key in ("matched_items", "missing_items", "partial_matches"):
        for item in match_data.get(key) or []:
            name = item.get("name") if isinstance(item, dict) else None
            if isinstance(name, str):
                names.append(name)
    return names


async def _gather_context(
    manager: MCPClientManager, timezone: str | None = None, without_pantry_ids: Collection[int] = ()
) -> tuple[
    list[str], dict[str, int], dict[str, float], list[str], list[str], list[dict[str, Any]], dict[str, float]
]:
    """The pantry, what is expiring, and the saved profile. `timezone` is the viewer's IANA zone, so
    "expiring" counts days on the same calendar the Pantry page shows (UTC when omitted).

    without_pantry_ids is a what-if, read only: the plan is evaluated as though those pantry rows were
    gone, so the Pantry page can say which days a removal would touch BEFORE it is confirmed. Nothing
    is written."""
    gone = set(without_pantry_ids)
    tz_args: dict[str, Any] = {"timezone": timezone} if timezone else {}
    pantry_result, expiring_result, profile_result = await asyncio.gather(
        manager.call_tool("pantry_manager", "get_pantry", tz_args),
        manager.call_tool("pantry_manager", "flag_expiring", tz_args),
        manager.call_tool("user_intelligence", "get_user_profile", {}),
    )

    pantry_names: list[str] = []
    pantry_rows: list[dict[str, Any]] = []
    if pantry_result.success and isinstance(pantry_result.data, dict):
        present = [r for r in pantry_result.data.get("items", []) if r.get("id") not in gone]
        pantry_names = usable_pantry_names(present)
        usable = set(pantry_names)
        pantry_rows = [r for r in present if r.get("name") in usable]

    # name -> calendar days from today until it runs out (flag_expiring counts them in the viewer's zone).
    expiring_days: dict[str, int] = {}
    if expiring_result.success and isinstance(expiring_result.data, dict):
        still_there = [r for r in expiring_result.data.get("items", []) if r.get("id") not in gone]
        usable_expiring, _waste = split_usable_and_waste(still_there)
        for item in usable_expiring:
            if item.get("name") and isinstance(item.get("days_remaining"), int):
                key = normalize_ingredient(item["name"])
                days_left = item["days_remaining"]
                expiring_days[key] = min(days_left, expiring_days.get(key, days_left))

    cuisine_preferences: dict[str, float] = {}
    if profile_result.success and isinstance(profile_result.data, dict):
        raw = profile_result.data.get("cuisine_preferences") or {}
        cuisine_preferences = {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))}

    # The saved profile's restrictions and dislikes apply to a plan exactly as they do to one recommendation.
    saved_restrictions: list[str] = []
    disliked: list[str] = []
    if profile_result.success and isinstance(profile_result.data, dict):
        for raw_r in profile_result.data.get("dietary_restrictions") or []:
            norm = normalize_dietary_restriction(str(raw_r)) or str(raw_r).strip().lower().replace("_", "-")
            if norm and norm not in saved_restrictions:
                saved_restrictions.append(norm)
        disliked = [str(d) for d in (profile_result.data.get("disliked_ingredients") or []) if d]

    recipe_ratings: dict[str, float] = {}
    if profile_result.success and isinstance(profile_result.data, dict):
        raw_ratings = profile_result.data.get("recipe_ratings") or {}
        recipe_ratings = {str(k): float(v) for k, v in raw_ratings.items() if isinstance(v, (int, float))}

    return (
        pantry_names,
        expiring_days,
        cuisine_preferences,
        saved_restrictions,
        disliked,
        pantry_rows,
        recipe_ratings,
    )


# How far back the cooked-meal history is read: the variety window (28 days) and the skip-day window (56).
HISTORY_DAYS_BACK = 56
RECOMMENDATION_DAYS_BACK = 14
WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _parse_day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


async def _gather_history(
    manager: MCPClientManager, today: date, recently_planned: dict[str, date]
) -> tuple[list[Sighting], list[date]]:
    """What the user has recently cooked, been recommended, and been shown in a plan (as sightings for
    planning.variety), and the dates of every cooked meal in the skip-day window. Same tools every other
    node calls; a failed call is just no history, never a failed plan."""
    meals_result, interactions_result = await asyncio.gather(
        manager.call_tool(
            "user_intelligence", "get_meal_history", {"days_back": HISTORY_DAYS_BACK}, required=False
        ),
        manager.call_tool(
            "user_intelligence",
            "get_interaction_history",
            {"days_back": RECOMMENDATION_DAYS_BACK, "limit": 50},
            required=False,
        ),
    )
    sightings: list[Sighting] = []
    meal_dates: list[date] = []
    if meals_result.success and isinstance(meals_result.data, dict):
        for meal in meals_result.data.get("meals") or []:
            when = _parse_day(meal.get("date"))
            if when is None:
                continue
            meal_dates.append(when)
            if meal.get("recipe_id"):
                sightings.append(Sighting(str(meal["recipe_id"]), "cooked", (today - when).days))
    if interactions_result.success and isinstance(interactions_result.data, dict):
        for row in interactions_result.data.get("interactions") or []:
            when = _parse_day(row.get("created_at"))
            if when is not None and row.get("recommended_recipe_id"):
                sightings.append(
                    Sighting(str(row["recommended_recipe_id"]), "recommended", (today - when).days)
                )
    for recipe_id, shown in recently_planned.items():
        sightings.append(Sighting(recipe_id, "planned", (today - shown).days))
    return sightings, meal_dates


def _with_signals(
    candidates: list[PlanCandidate], recipe_ratings: dict[str, float], seen: dict[str, Seen]
) -> list[PlanCandidate]:
    """Each candidate with the user's own rating of it and how recently they have seen it."""
    out: list[PlanCandidate] = []
    for c in candidates:
        update: dict[str, Any] = {}
        if c.recipe_id in recipe_ratings:
            update["rating_adjustment"] = recipe_rating_adjustment(recipe_ratings[c.recipe_id])
        if c.recipe_id in seen:
            update["variety_score"] = seen[c.recipe_id].score
            update["seen_note"] = seen[c.recipe_id].note
        out.append(c.model_copy(update=update) if update else c)
    return out


def _candidate_from(
    recipe_id: str,
    recipe: dict[str, Any],
    match_data: dict[str, Any],
    cuisine_preferences: dict[str, float],
    expiring_days: dict[str, int],
) -> PlanCandidate:
    """One recipe's search entry plus its match against the pantry, as the scheduler's input shape."""
    all_names = _all_ingredient_names(match_data)
    cuisine = recipe.get("cuisine")
    uses_expiring = [n for n in all_names if normalize_ingredient(n) in expiring_days]
    missing_names = [
        item.get("name")
        for item in match_data.get("missing_items") or []
        if isinstance(item, dict) and item.get("name")
    ]
    return PlanCandidate(
        recipe_id=recipe_id,
        name=recipe.get("name", recipe_id),
        cuisine=cuisine,
        meal_type=recipe.get("meal_type"),
        cook_time_minutes=recipe.get("cook_time_minutes"),
        match_score=float(match_data.get("match_score", 0.0)),
        can_cook=bool(match_data.get("can_cook", False)),
        critical_missing=list(match_data.get("critical_missing") or []),
        missing_ingredient_names=[str(n) for n in missing_names],
        all_ingredient_names=all_names,
        protein_type=_protein_type(all_names),
        uses_expiring_ingredient_names=uses_expiring,
        cuisine_score=lookup_cuisine_score(cuisine_preferences, cuisine, NEUTRAL_CUISINE_SCORE),
        repetition_score=0.0,
        repetition_recommendation=None,
        expiring_days_remaining={n: expiring_days[normalize_ingredient(n)] for n in uses_expiring},
        matched_ingredient_names=[
            str(i["name"])
            for i in match_data.get("matched_items") or []
            if isinstance(i, dict) and i.get("name")
        ],
        matched_recipe_names={
            str(i["name"]): str(i["recipe_name"])
            for i in match_data.get("matched_items") or []
            if isinstance(i, dict) and i.get("name") and i.get("recipe_name")
        },
        covered_ingredients=[
            CoveredIngredient(
                name=str(g["name"]), importance=str(g["importance"]), note=str(g["covered_note"])
            )
            for g in grocery_ingredients(match_data)
            if g["covered_note"]
        ],
    )


async def _build_candidates(
    manager: MCPClientManager,
    dietary_restrictions: list[str],
    max_cook_time_minutes: int | None,
    avoid_ingredients: list[str],
    pantry_names: list[str],
    expiring_days: dict[str, int],
    cuisine_preferences: dict[str, float],
    disliked: list[str] | None = None,
    max_candidates: int = MAX_PLANNING_CANDIDATES,
    skip: Collection[str] = (),
) -> list[PlanCandidate]:
    """The candidate pool: the `max_candidates` best matches for the pantry that are NOT in `skip`.

    `skip` is applied BEFORE the cap. A re-roll that excludes what the user has already seen would
    otherwise shrink a fixed top-40 until nothing was left (three re-rolls on a week); asking the
    search for `max_candidates + len(skip)` and dropping the skipped ids before they are matched
    gives every re-roll the best forty that remain, and spends no matcher call on a recipe that
    cannot be chosen.
    """
    # cuisine is deliberately NOT passed as a hard filter here — see
    # this module's own report to the user: hard-filtering to one
    # cuisine would make "avoid the same cuisine on consecutive days"
    # impossible to satisfy at all. Cuisine still shapes the plan, via
    # cuisine_score below, exactly the way agent/nodes/match_rank.py
    # already uses a learned cuisine preference as a scoring signal
    # rather than a filter.
    # Only tag-backed restrictions are search filters; the rest are enforced on ingredient lists
    # below (mealsight.matching.diet). Nutrition-based ones are not supported by the planner.
    all_restrictions = [r.lower().replace("_", "-") for r in dietary_restrictions]
    split = split_restrictions(all_restrictions)
    dietary_restrictions = split.tag_filters
    search_result = await manager.call_tool(
        "recipe_engine",
        "search_recipes",
        {
            "dietary_filters": dietary_restrictions,
            "max_cook_time": max_cook_time_minutes,
            "cuisine": None,
            "meal_type": None,
            "max_results": max_candidates + len(skip),
            "pantry_ingredients": pantry_names,
        },
    )
    if not (search_result.success and isinstance(search_result.data, dict)):
        raise PlanConstraintsUnsatisfiable(0, "recipe search itself failed — no candidates to plan from.")
    found = search_result.data.get("results", [])
    results = [r for r in found if str(r.get("recipe_id") or r.get("id")) not in skip][:max_candidates]
    if found and not results:
        # Everything the search found was skipped (a re-roll that has seen it all): not a failed
        # search. No pool, so the scheduler names the first day it cannot fill, as it always has,
        # and the page says what to do.
        return []
    if not results:
        raise PlanConstraintsUnsatisfiable(
            0,
            "no recipes matched the given dietary restrictions and cook-time limit at all — "
            "there is nothing honest to plan with.",
        )

    avoid_normalized = {normalize_ingredient(name) for name in avoid_ingredients}

    candidates: list[PlanCandidate] = []
    for recipe in results:
        recipe_id = recipe.get("recipe_id") or recipe.get("id")
        if not recipe_id:
            continue
        match_result = await manager.call_tool(
            "recipe_engine",
            "match_ingredients",
            {
                "recipe_id": recipe_id,
                "available_ingredients": pantry_names,
                # ALL restrictions: the matcher judges substitutes against ingredient-enforced ones too.
                "dietary_restrictions": all_restrictions,
                "avoid_ingredients": avoid_ingredients,
            },
        )
        if not (match_result.success and isinstance(match_result.data, dict)):
            continue
        match_data = match_result.data
        all_names = _all_ingredient_names(match_data)

        if violated_ingredient_restrictions(split.ingredient, all_names):
            continue

        if avoid_normalized and (
            any(normalize_ingredient(n) in avoid_normalized for n in all_names)
            or avoid_ingredient_hits(avoid_ingredients, all_names)
        ):
            continue

        candidates.append(
            _candidate_from(str(recipe_id), recipe, match_data, cuisine_preferences, expiring_days)
        )

    if not candidates:
        raise PlanConstraintsUnsatisfiable(
            0, "avoid_ingredients excluded every candidate the search itself found."
        )

    if disliked:
        # A dislike removes a recipe only while enough others remain to plan with.
        clean = [c for c in candidates if not avoid_ingredient_hits(disliked, c.all_ingredient_names)]
        if clean:
            candidates = clean

    candidates.sort(key=lambda c: c.match_score, reverse=True)
    tier = candidates[:REPETITION_CHECK_TOP_K]
    enriched: dict[str, PlanCandidate] = {c.recipe_id: c for c in candidates}
    for candidate in tier:
        rep_result = await manager.call_tool(
            "user_intelligence", "check_repetition", {"recipe_id": candidate.recipe_id}, required=False
        )
        if rep_result.success and isinstance(rep_result.data, dict):
            enriched[candidate.recipe_id] = candidate.model_copy(
                update={
                    "repetition_score": float(rep_result.data.get("repetition_score", 0.0)),
                    "repetition_recommendation": rep_result.data.get("recommendation"),
                }
            )

    return list(enriched.values())


async def _enrich_day(
    manager: MCPClientManager,
    day: Any,
    servings: int,
    date_text: str | None = None,
    pantry_rows: list[dict[str, Any]] | None = None,
    ledger: PantryLedger | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None, DayRunsOut]:
    """Returns (missing_by_recipe entry for create_grocery_list,
    nutrition data or None, sufficiency or None, what runs out on this day).
    Scales each missing ingredient's own quantity from the recipe's real base servings to the plan's target
    servings — a plain float scale, not scaled display-string
    round-tripping (scale_recipe's own quantity_display is formatted
    for a human to read, not for create_grocery_list's numeric field)."""
    recipe_result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": day.recipe_id})
    missing_ingredients: list[dict[str, Any]] = []
    if recipe_result.success and isinstance(recipe_result.data, dict):
        # The cook's own scaling and definition of what one cook takes (pantry.deduction). An item used whole
        # (an egg, a tin) is a whole one per cook, so three cooks of half an egg are three eggs and the list
        # agrees with the pantry by construction. A divisible item stays exact, and the list rounds the TOTAL
        # up (four cooks of a quarter tomato are one tomato).
        scale = scale_factor(servings, recipe_result.data.get("servings_base"))

        def per_cook(name: str, source: dict[str, Any] | None) -> float | None:
            quantity = source.get("quantity") if source else None
            if quantity is None:
                return None
            return amount_to_deduct(
                float(quantity),
                scale,
                canonical=normalize_ingredient(name),
                raw_name=str(source.get("name") or name) if source else name,
                unit=source.get("unit") if source else None,
            ).amount

        by_name = {
            normalize_ingredient(ing["name"]): ing
            for ing in recipe_result.data.get("ingredients", [])
            if isinstance(ing, dict) and ing.get("name")
        }
        for name in day.missing_ingredient_names:
            source = by_name.get(normalize_ingredient(name))
            unit = source.get("unit") if source else None
            # get_recipe's own ingredient importance when the name
            # resolves back to it; "important" as a safe, non-critical
            # default otherwise (a name match_ingredients reported that
            # this lookup couldn't re-find is rare enough — a genuine
            # naming mismatch — that guessing "critical" would overstate
            # the gap more often than "important" would understate it).
            importance = source.get("importance") if source else "important"
            missing_ingredients.append(
                {
                    "name": name,
                    "quantity": per_cook(name, source),
                    "unit": unit,
                    "importance": importance,
                    "covered_note": None,
                }
            )

    # Lines the pantry only COVERS (a substitute, a less specific form) stay on the list with their note, the
    # same as in a recommendation, so the two surfaces agree about what to buy.
    if recipe_result.success and isinstance(recipe_result.data, dict):
        for covered in day.covered_ingredients:
            source = by_name.get(normalize_ingredient(covered.name))
            missing_ingredients.append(
                {
                    "name": covered.name,
                    "quantity": per_cook(covered.name, source),
                    "unit": source.get("unit") if source else None,
                    "importance": covered.importance,
                    "covered_note": covered.note,
                }
            )

    nutrition_result = await manager.call_tool(
        "recipe_engine", "calculate_nutrition", {"recipe_id": day.recipe_id, "servings": servings}
    )
    nutrition_data = (
        nutrition_result.data
        if nutrition_result.success and isinstance(nutrition_result.data, dict)
        else None
    )

    sufficiency: dict[str, Any] | None = None
    if recipe_result.success and isinstance(recipe_result.data, dict) and pantry_rows:
        # Is there enough of what the pantry has for THIS day, at the plan's servings? Display only: it does
        # not change which recipes are chosen, or can_cook.
        matched = [
            {"name": name, "recipe_name": day.matched_recipe_names.get(name)}
            for name in day.matched_ingredient_names
        ]
        sufficiency = check_sufficiency(
            recipe_result.data.get("ingredients") or [],
            matched,
            pantry_rows,
            servings=servings,
            servings_base=recipe_result.data.get("servings_base"),
        ).model_dump(mode="json")

    # What EARLIER days have already taken from the same rows (the display above checks this day against the
    # whole pantry). The day draws only if it is cookable, so the days that are can be cooked together.
    runs_out = DayRunsOut(now=[], when_cooked=[])
    if ledger is not None and recipe_result.success and isinstance(recipe_result.data, dict):
        runs_out = ledger.day(
            day.day_index,
            recipe_result.data.get("ingredients") or [],
            [
                {"name": name, "recipe_name": day.matched_recipe_names.get(name)}
                for name in day.matched_ingredient_names
            ],
            servings=servings,
            servings_base=recipe_result.data.get("servings_base"),
            cookable=day.can_cook,
        )
        # What runs out once every day is cooked is bought for, so the shopping list and the readiness note
        # agree. (Counting only the days cookable today would leave out a day waiting on a purchase.)
        for gone in runs_out.when_cooked:
            missing_ingredients.append(
                {
                    "name": gone.name,
                    "quantity": gone.short_by,
                    "unit": gone.unit,
                    "importance": "important",
                    "covered_note": None,
                }
            )

    grocery_entry = {
        "recipe_id": day.recipe_id,
        "recipe_name": day.name,
        "missing_ingredients": missing_ingredients,
        "day": date_text,
    }
    return grocery_entry, nutrition_data, sufficiency, runs_out


async def _locked_candidate(
    manager: MCPClientManager,
    recipe_id: str,
    pantry_names: list[str],
    cuisine_preferences: dict[str, float],
    expiring_days: dict[str, int],
    all_restrictions: list[str],
    avoid_ingredients: list[str],
) -> tuple[PlanCandidate, list[str]] | None:
    """A user-fixed recipe as a candidate, plus anything about it that now clashes with the plan's settings.

    The recipe is fetched by id, not looked up in the search pool: a locked day must survive a pantry or
    filter change that would have dropped it from the search. None means the recipe no longer exists. The
    conflicts are reported, never acted on: a lock means "keep this", and the user is told, not overruled.
    """
    recipe_result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": recipe_id})
    if not (recipe_result.success and isinstance(recipe_result.data, dict)):
        return None
    recipe = recipe_result.data
    if recipe.get("error"):  # recipe_engine's structured not_found
        return None
    match_result = await manager.call_tool(
        "recipe_engine",
        "match_ingredients",
        {
            "recipe_id": recipe_id,
            "available_ingredients": pantry_names,
            "dietary_restrictions": all_restrictions,
            "avoid_ingredients": avoid_ingredients,
        },
    )
    match_data = match_result.data if match_result.success and isinstance(match_result.data, dict) else {}
    if match_data.get("error"):
        match_data = {}
    candidate = _candidate_from(recipe_id, recipe, match_data, cuisine_preferences, expiring_days)

    split = split_restrictions(all_restrictions)
    tags = {str(t).lower().replace("-", "_") for t in recipe.get("dietary_tags") or []}
    conflicts = [f"not {t.replace('_', '-')}" for t in split.tag_filters if t not in tags]
    conflicts += violated_ingredient_restrictions(split.ingredient, candidate.all_ingredient_names)
    if avoid_ingredients:
        hits = avoid_ingredient_hits(avoid_ingredients, candidate.all_ingredient_names)
        conflicts += [f"contains {hit}" for hit in hits]
    return candidate, conflicts


def _pantry_fingerprint(pantry_names: list[str]) -> str:
    """A short, order-free digest of what is usable in the pantry, so a stored plan can tell whether the
    pantry it was made from is still the pantry now.
    """
    digest = hashlib.sha256("\n".join(sorted(set(pantry_names))).encode()).hexdigest()
    return digest[:12]


def _done_day(
    index: int, date_text: str, candidate: PlanCandidate, servings: int, still_needed: list[str] | None = None
) -> dict[str, Any]:
    return {
        "day_index": index,
        "date": date_text,
        "state": "done",
        "locked": True,
        "recipe_id": candidate.recipe_id,
        "recipe_name": candidate.name,
        "cuisine": candidate.cuisine,
        "servings": servings,
        **({"still_needed": still_needed} if still_needed else {}),
    }


def _runs_out_json(run: RunsOut) -> dict[str, Any]:
    return {**run.model_dump(mode="json"), "short_by": run.short_by}


def _overlap(planned: list[dict[str, Any]], assignments: list[Any]) -> dict[str, Any]:
    """What the plan shares across days, worked out from the day assignments (the scheduler only reports,
    per day, what a day shares with EARLIER days; the days themselves are not in that).

    to-buy lines are what a day has to buy: missing outright, plus covered-by-a-substitute (the lines on
    the shopping list). shared_ingredients are the to-buy lines more than one day needs, with the days;
    purchases_saved is how many fewer lines are bought than if each day bought its own; already_have is
    every ingredient the pantry covers, with the days that use it.
    """
    by_index = {a.day_index: a for a in assignments}
    buy: dict[str, list[str]] = {}
    covered_names: set[str] = set()
    have: dict[str, list[str]] = {}
    for day in planned:
        assignment = by_index.get(day["day_index"])
        names = list(day["missing_ingredient_names"])
        if assignment is not None:
            names += [c.name for c in assignment.covered_ingredients]
            covered_names.update(c.name for c in assignment.covered_ingredients)
            for name in assignment.matched_ingredient_names:
                have.setdefault(name, []).append(day["date"])
        for name in dict.fromkeys(names):
            buy.setdefault(name, []).append(day["date"])
    shared = [
        {"name": name, "days": dates, "covered": name in covered_names}
        for name, dates in sorted(buy.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(dates) > 1
    ]
    lines = sum(len(dates) for dates in buy.values())
    return {
        "buy_names": list(buy),
        "shared_ingredients": shared,
        "purchases_saved": lines - len(buy),
        "already_have": [{"name": n, "days": d} for n, d in sorted(have.items())],
    }


async def list_recipe_options(
    dietary_restrictions: list[str] | None = None,
    max_cook_time_minutes: int | None = None,
    avoid_ingredients: list[str] | None = None,
    *,
    disliked_ingredients: list[str] | None = None,
    exclude_recipe_ids: list[str] | None = None,
    manager: MCPClientManager,
    timezone: str | None = None,
) -> dict[str, Any]:
    """Every recipe eligible for a day under the plan's settings, for the swap picker.

    Eligible means what the planner itself requires: the dietary restrictions (the saved profile's too), the
    cook-time limit and the avoid list all hold, and the recipe is not in exclude_recipe_ids (the ones
    already in the plan). Dislikes only remove a recipe while others remain, as in planning. Cookable from
    the pantry first, then by how much of the recipe the pantry covers. No scheduling is done: this is a
    list to choose from.
    """
    (
        pantry_names,
        expiring_days,
        cuisine_preferences,
        saved_restrictions,
        disliked,
        _rows,
        _ratings,
    ) = await _gather_context(manager, timezone)
    restrictions = list(
        dict.fromkeys(
            [*(r.lower().replace("_", "-") for r in dietary_restrictions or []), *saved_restrictions]
        )
    )
    disliked = list(dict.fromkeys([*disliked, *(disliked_ingredients or [])]))
    try:
        pool = await _build_candidates(
            manager,
            restrictions,
            max_cook_time_minutes,
            avoid_ingredients or [],
            pantry_names,
            expiring_days,
            cuisine_preferences,
            disliked,
            max_candidates=MAX_OPTION_CANDIDATES,
        )
    except PlanConstraintsUnsatisfiable:
        return {"options": [], "considered": 0}
    skip = set(exclude_recipe_ids or [])
    eligible = [c for c in pool if c.recipe_id not in skip]
    eligible.sort(key=lambda c: (not c.can_cook, -c.match_score, c.name))
    return {
        "options": [
            {
                "recipe_id": c.recipe_id,
                "name": c.name,
                "cuisine": c.cuisine,
                "cook_time_minutes": c.cook_time_minutes,
                "match_score": c.match_score,
                "can_cook": c.can_cook,
                "protein_type": c.protein_type,
                "missing_count": len(c.missing_ingredient_names),
            }
            for c in eligible
        ],
        "considered": len(pool),
    }


async def generate_meal_plan(
    days: int = 5,
    servings: int = 2,
    dietary_restrictions: list[str] | None = None,
    max_cook_time_minutes: int | None = None,
    avoid_ingredients: list[str] | None = None,
    *,
    disliked_ingredients: list[str] | None = None,
    start_date: date | None = None,
    day_specs: list[PlanDaySpec] | None = None,
    exclude_recipe_ids: list[str] | None = None,
    use_overlap_optimization: bool = True,
    manager: MCPClientManager | None = None,
    trace_id: str | None = None,
    timezone: str | None = None,
    today: date | None = None,
    allow_partial: bool = False,
    recently_planned: dict[str, date] | None = None,
    pinned_days: Collection[int] | None = None,
    without_pantry_ids: Collection[int] = (),
) -> dict[str, Any]:
    """Runs one full multi-day meal plan end to end, or re-plans the open days of an existing one.

    timezone is the viewer's IANA zone (the one the pantry endpoints carry): "today", the default start
        date, and every expiry count are in that zone, so the plan agrees with the Pantry page. Omitted,
        UTC is used. start_date is day 0 (default: today). Day i is ALWAYS start_date + i days, and the
        result carries that date on every day: the scheduler's index and the calendar date have one
        source and cannot drift apart.

    day_specs, one per day, says what the user has settled: "locked" keeps a recipe, "off" cooks
        nothing, "open" lets the scheduler choose. Omitted, every day is open (a brand new plan).
        exclude_recipe_ids keeps the open days from choosing those recipes, which is how a swap or
        re-roll does not hand back what was just rejected. With no open day left nothing is searched:
        the plan is just re-evaluated (shopping list, nutrition, expiry) against the pantry as it is
        now. Mirrors run_ recommendation's own manager-reuse contract exactly: pass an already-started
        MCPClientManager (mealsight.api holds one for the process lifetime) to reuse its live
        subprocesses, or omit it to start and tear down a fresh one for just this call.

    use_overlap_optimization exists to MEASURE the cross-day overlap term's real effect (see this
        project's own verification run, section 3) — always True for a real user-facing plan; setting it
        False is a diagnostic, not a feature.

    allow_partial: by default (False) a plan with a day no eligible recipe can fill is refused with
        PlanConstraintsUnsatisfiable. True returns the days that CAN be filled, marks the rest
        state "unfilled", sets plan_status "partial", and lists the relaxations that would fill them
        (each one tried, not guessed). Only when not a single day can be planned is it refused, and the
        exception then carries the same relaxations (none at all: the request itself is impossible).

    recently_planned: recipe id -> the date a plan the user was shown included it (the browser keeps
        these), the "planned" signal of cross-plan variety.

    Raises PlanConstraintsUnsatisfiable when the given constraints genuinely cannot be filled honestly
        (see build_schedule's own docstring for exactly when this fires; its day_index names the day)
        or ValueError for a bad days/servings/day_specs.
    """
    if days <= 0:
        raise ValueError(f"days must be a positive integer, got {days}.")
    if servings <= 0:
        raise ValueError(f"servings must be a positive integer, got {servings}.")
    specs = day_specs if day_specs is not None else [PlanDaySpec() for _ in range(days)]
    if len(specs) != days:
        raise ValueError(f"day_specs must have one entry per day ({days}), got {len(specs)}.")
    for index, spec in enumerate(specs):
        if spec.state in ("locked", "done") and not spec.recipe_id:
            raise ValueError(f"day {index + 1} is {spec.state} but names no recipe.")
    pinned = frozenset(pinned_days or ())
    leftover_plan = resolve_leftovers(specs, pinned)
    specs = leftover_plan.specs
    leftover_of = {i: src for src, idxs in leftover_plan.sources.items() for i in idxs}

    def portions_of(index: int) -> int:
        """What one eating day of this day is planned for: the day's own figure when the user fixed one (a
        lock keeps it when the plan's servings change), otherwise the plan's servings."""
        return specs[index].servings or servings

    def cook_servings(index: int) -> int:
        """What a cook day makes: its portions, once more for each leftover day that eats from it. A cooked
        day is what the meal history recorded and nothing is added to it: that cook has happened."""
        if specs[index].state == "done" and specs[index].servings:
            return specs[index].servings or servings
        return portions_of(index) * (1 + len(leftover_plan.sources.get(index, [])))

    zone = resolve_timezone(timezone)
    today = today or today_in(zone)
    start = start_date or today
    start_offset = (start - today).days

    trace_id = trace_id or str(uuid.uuid4())
    bind_trace_id(trace_id)
    started_at = time.monotonic()
    logger.info("meal_plan_started", trace_id=trace_id, days=days, servings=servings, start=start.isoformat())

    dietary_restrictions = dietary_restrictions or []
    avoid_ingredients = avoid_ingredients or []

    async def _run(active_manager: MCPClientManager) -> dict[str, Any]:
        (
            pantry_names,
            expiring_days,
            cuisine_preferences,
            saved_restrictions,
            disliked,
            pantry_rows,
            recipe_ratings,
        ) = await _gather_context(active_manager, timezone, without_pantry_ids)
        sightings, meal_dates = await _gather_history(active_manager, today, recently_planned or {})
        seen = variety_scores(sightings)
        disliked = list(dict.fromkeys([*disliked, *(disliked_ingredients or [])]))
        merged_restrictions = list(
            dict.fromkeys([*(r.lower().replace("_", "-") for r in dietary_restrictions), *saved_restrictions])
        )

        fixed: dict[int, PlanCandidate] = {}
        conflicts_by_day: dict[int, list[str]] = {}
        unavailable: dict[int, PlanDaySpec] = {}
        done_known: dict[int, PlanCandidate] = {}
        done_owed: dict[int, PlanCandidate] = {}  # a cooked day that still owes the shopping list something
        done_unknown: dict[int, PlanDaySpec] = {}
        for index, spec in enumerate(specs):
            if spec.state not in ("locked", "done") or not spec.recipe_id:
                continue
            built = await _locked_candidate(
                active_manager,
                spec.recipe_id,
                pantry_names,
                cuisine_preferences,
                expiring_days,
                merged_restrictions,
                avoid_ingredients,
            )
            if spec.state == "done":
                if built is None:
                    done_unknown[index] = spec  # cooked, then the recipe was removed: still a cooked day
                else:
                    # Counts as used (no repeat, protein cap, cuisine adjacency) but asks nothing of the
                    # pantry any more: it was bought, cooked and logged.
                    done_known[index] = built[0]
                    # What the cook could not take off the pantry and nobody has bought since: still to buy.
                    wanted = {normalize_ingredient(n) for n in spec.still_needed}
                    still_owed = [
                        name
                        for name in built[0].missing_ingredient_names
                        if normalize_ingredient(name) in wanted
                    ]
                    if still_owed:
                        done_owed[index] = built[0].model_copy(
                            update={"missing_ingredient_names": still_owed, "covered_ingredients": []}
                        )
                    fixed[index] = built[0].model_copy(
                        update={
                            "missing_ingredient_names": [],
                            "critical_missing": [],
                            "uses_expiring_ingredient_names": [],
                            "expiring_days_remaining": {},
                            "covered_ingredients": [],
                            "matched_ingredient_names": [],
                            "matched_recipe_names": {},
                        }
                    )
                continue
            if built is None:
                unavailable[index] = spec
                continue
            fixed[index] = built[0]
            conflicts_by_day[index] = built[1]

        off_days = {i for i, spec in enumerate(specs) if spec.state == "off"}
        leftover_days = {i for i, spec in enumerate(specs) if spec.state == "leftover"}
        open_days = [i for i, spec in enumerate(specs) if spec.state == "open"]
        schedule_args: dict[str, Any] = {
            "fixed": fixed,
            "off_days": {*off_days, *unavailable, *done_unknown, *leftover_days},
            "excluded_recipe_ids": exclude_recipe_ids or [],
            "start_offset_days": start_offset,
        }

        async def _candidates_for(
            restrictions: list[str], max_time: int | None, avoid: list[str]
        ) -> list[PlanCandidate]:
            built = await _build_candidates(
                active_manager,
                restrictions,
                max_time,
                avoid,
                pantry_names,
                expiring_days,
                cuisine_preferences,
                disliked,
                skip={*(exclude_recipe_ids or ()), *(c.recipe_id for c in fixed.values())},
            )
            return _with_signals(built, recipe_ratings, seen)

        async def _relaxations() -> list[dict[str, Any]]:
            """What, if the user changed it, would fill the days that cannot be filled now. Each lever is
            TRIED (the pool is rebuilt and the schedule re-run), so none is a guess. A lever that gains no
            day is not offered; an empty list means nothing short of a different request will do."""
            levers: list[tuple[str, str, str | None, list[str], int | None, list[str]]] = []
            if max_cook_time_minutes is not None:
                levers.append(
                    (
                        "Allow recipes of any cooking time",
                        "max_cook_time",
                        None,
                        merged_restrictions,
                        None,
                        avoid_ingredients,
                    )
                )
            for restriction in merged_restrictions:
                rest = [r for r in merged_restrictions if r != restriction]
                label = f"Drop the “{restriction}” restriction"
                levers.append(
                    (label, "restriction", restriction, rest, max_cook_time_minutes, avoid_ingredients)
                )
            for term in avoid_ingredients:
                rest_avoid = [a for a in avoid_ingredients if a != term]
                label = f"Stop avoiding “{term}”"
                levers.append((label, "avoid", term, merged_restrictions, max_cook_time_minutes, rest_avoid))
            found: list[dict[str, Any]] = []
            for label, kind, value, restrictions, max_time, avoid in levers:
                try:
                    pool = await _candidates_for(restrictions, max_time, avoid)
                    trial = build_schedule(
                        pool,
                        days,
                        settings.max_same_protein_per_week,
                        enable_overlap_bonus=False,
                        allow_partial=True,
                        **schedule_args,
                    )
                except PlanConstraintsUnsatisfiable:
                    continue
                filled = len(open_days) - len(trial.unfilled)
                if filled > planned_open:
                    found.append(
                        {
                            "change": label,
                            "kind": kind,
                            "value": value,
                            "fills_days": filled,
                            "of_days": len(open_days),
                        }
                    )
            found.sort(key=lambda r: -r["fills_days"])
            return found

        candidates: list[PlanCandidate] = []
        planned_open = 0
        if open_days:
            try:
                candidates = await _candidates_for(
                    merged_restrictions, max_cook_time_minutes, avoid_ingredients
                )
            except PlanConstraintsUnsatisfiable as exc:
                if not allow_partial:
                    raise
                raise PlanConstraintsUnsatisfiable(exc.day_index, exc.reason, await _relaxations()) from exc
        # A day whose locked recipe no longer exists is neither planned nor open: it is reported as
        # such, and the user decides (swap it, or remove it). Treating it as off for scheduling
        # keeps it from being refilled.
        schedule = build_schedule(
            candidates,
            days,
            settings.max_same_protein_per_week,
            enable_overlap_bonus=use_overlap_optimization,
            allow_partial=allow_partial,
            **schedule_args,
        )
        planned_open = len(open_days) - len(schedule.unfilled)
        relaxations: list[dict[str, Any]] = []
        if schedule.unfilled:
            relaxations = await _relaxations()
            if not schedule.days:
                raise PlanConstraintsUnsatisfiable(
                    schedule.unfilled[0], schedule.unfilled_reason or "no day could be filled.", relaxations
                )

        missing_by_recipe = []
        nutrition_by_day: dict[int, dict[str, Any] | None] = {}
        by_index: dict[int, dict[str, Any]] = {}
        ledger = PantryLedger(pantry_rows) if pantry_rows else None
        presence_cookable = {d.day_index: d.can_cook for d in schedule.days}
        for day in sorted(schedule.days, key=lambda d: d.day_index):
            date_text = (start + timedelta(days=day.day_index)).isoformat()
            day_servings = cook_servings(day.day_index)
            if day.day_index in done_known:
                owed = done_owed.get(day.day_index)
                if owed is not None:
                    owed_entry, _nutrition, _sufficiency, _runs = await _enrich_day(
                        active_manager, owed, day_servings, date_text, None, None
                    )
                    missing_by_recipe.append(owed_entry)
                by_index[day.day_index] = _done_day(
                    day.day_index,
                    date_text,
                    done_known[day.day_index],
                    day_servings,
                    owed.missing_ingredient_names if owed is not None else None,
                )
                done_nutrition = await active_manager.call_tool(
                    "recipe_engine",
                    "calculate_nutrition",
                    {"recipe_id": day.recipe_id, "servings": day_servings},
                )
                nutrition_by_day[day.day_index] = (
                    done_nutrition.data
                    if done_nutrition.success
                    and isinstance(done_nutrition.data, dict)
                    and not done_nutrition.data.get("error")
                    else None
                )
                continue
            grocery_entry, nutrition_data, sufficiency, runs_out = await _enrich_day(
                active_manager, day, day_servings, date_text, pantry_rows, ledger
            )
            missing_by_recipe.append(grocery_entry)
            nutrition_by_day[day.day_index] = nutrition_data
            by_index[day.day_index] = {
                "day_index": day.day_index,
                "date": (start + timedelta(days=day.day_index)).isoformat(),
                "state": "planned",
                "locked": day.locked,
                "recipe_id": day.recipe_id,
                "recipe_name": day.name,
                "cuisine": day.cuisine,
                "protein_type": day.protein_type,
                "servings": day_servings,
                "portions": portions_of(day.day_index),
                "leftover_days": [
                    (start + timedelta(days=i)).isoformat()
                    for i in leftover_plan.sources.get(day.day_index, [])
                ],
                "match_score": day.match_score,
                # Cookable from the pantry AND with what the days before it leave (pantry.depletion).
                "can_cook": day.can_cook and not runs_out.now,
                "runs_out": [_runs_out_json(r) for r in runs_out.now],
                "runs_out_when_cooked": [_runs_out_json(r) for r in runs_out.when_cooked],
                "uses_expiring_ingredient_names": day.uses_expiring_ingredient_names,
                "expiring_uses": [
                    {"name": name, "expires_on": (today + timedelta(days=left)).isoformat()}
                    for name, left in day.expiring_days_remaining.items()
                ],
                "missing_ingredient_names": day.missing_ingredient_names,
                "shared_missing_ingredient_names": day.shared_missing_ingredient_names,
                "cuisine_repeat_forced": day.cuisine_repeat_forced,
                "restriction_conflicts": conflicts_by_day.get(day.day_index, []),
                "sufficiency": sufficiency,
                "seen_note": day.seen_note,
            }
        for index in range(days):
            date_text = (start + timedelta(days=index)).isoformat()
            if index in unavailable:
                spec = unavailable[index]
                by_index[index] = {
                    "day_index": index,
                    "date": date_text,
                    "state": "unavailable",
                    "locked": True,
                    "recipe_id": spec.recipe_id,
                    "recipe_name": spec.recipe_name,
                    "reason": "This recipe is no longer in the recipe database. Swap the day or remove it.",
                }
            elif index in done_unknown:
                spec = done_unknown[index]
                by_index[index] = {
                    "day_index": index,
                    "date": date_text,
                    "state": "done",
                    "locked": True,
                    "recipe_id": spec.recipe_id,
                    "recipe_name": spec.recipe_name or spec.recipe_id,
                    "cuisine": None,
                    "servings": cook_servings(index),
                }
            elif index in off_days:
                by_index[index] = {"day_index": index, "date": date_text, "state": "off", "locked": False}
            elif index in schedule.unfilled:
                by_index[index] = {
                    "day_index": index,
                    "date": date_text,
                    "state": "unfilled",
                    "locked": False,
                    "reason": "No recipe is left that fits your settings for this day.",
                }
        for index in sorted(leftover_days):
            src = leftover_of.get(index)
            source_day = by_index.get(src) if src is not None else None
            date_text = (start + timedelta(days=index)).isoformat()
            if (
                source_day is not None
                and source_day["state"] in ("planned", "done")
                and source_day.get("recipe_id")
            ):
                by_index[index] = {
                    "day_index": index,
                    "date": date_text,
                    "state": "leftover",
                    "locked": False,
                    "source_index": src,
                    "source_date": source_day["date"],
                    "recipe_id": source_day["recipe_id"],
                    "recipe_name": source_day["recipe_name"],
                    "cuisine": source_day.get("cuisine"),
                    # Portions eaten that day: what its cook day was planned for per eating day. A cooked
                    # source records what was made in total, so its portions are the plan's.
                    "servings": portions_of(src)
                    if src is not None and source_day["state"] == "planned"
                    else servings,
                }
            else:
                by_index[index] = {
                    "day_index": index,
                    "date": date_text,
                    "state": "unfilled",
                    "locked": False,
                    "reason": "The day this was leftovers from could not be cooked.",
                }
        plan_days = [by_index[i] for i in range(days)]
        eating: list[EatingDay] = []
        for plan_day in plan_days:
            if plan_day["state"] in ("planned", "done"):
                eating.append(
                    EatingDay(
                        plan_day["date"],
                        plan_day["recipe_name"],
                        False,
                        nutrition_by_day.get(plan_day["day_index"]),
                    )
                )
            elif plan_day["state"] == "leftover":
                eating.append(
                    EatingDay(
                        plan_day["date"],
                        plan_day["recipe_name"],
                        True,
                        nutrition_by_day.get(plan_day["source_index"]),
                    )
                )
        planned = [d for d in plan_days if d["state"] == "planned"]

        # Which later days may become each cook day's leftovers, and where each leftover day could
        # be moved: the same rules that refuse a bad request. The user's LOCKS are deliberately not
        # applied here: they change on the page without a request, so the page applies them live
        # (and says why nothing is offered); the server still refuses a locked day if one is asked
        # for.
        def offered(targets: list[int]) -> list[dict[str, Any]]:
            return [
                {
                    "day_index": target,
                    "date": plan_days[target]["date"],
                    "replaces": plan_days[target].get("recipe_name")
                    if plan_days[target]["state"] == "planned"
                    else None,
                }
                for target in targets
            ]

        for plan_day in planned:
            source = plan_day["day_index"]
            plan_day["leftover_options"] = offered(leftover_options(specs, source))
            plan_day["leftover_reason"] = no_options_reason(specs, source)
        for plan_day in plan_days:
            if plan_day["state"] == "leftover":
                plan_day["move_options"] = offered(move_options(specs, plan_day["day_index"]))
                plan_day["move_reason"] = no_move_reason(specs, plan_day["day_index"])

        grocery_list = None
        if missing_by_recipe:
            grocery_result = await active_manager.call_tool(
                "pantry_manager",
                "create_grocery_list",
                # Not persisted: a plan keeps its own list (and its ticks) in the browser, and must not
                # replace the active list the Grocery page shows every time a day is swapped.
                {"missing_by_recipe": missing_by_recipe, "persist": False},
            )
            if grocery_result.success and isinstance(grocery_result.data, dict):
                grocery_list = grocery_result.data

        overlap = _overlap(planned, schedule.days)
        all_missing = set(overlap["buy_names"]) | {
            normalize_ingredient(r["name"]) for d in planned for r in d.get("runs_out_when_cooked", [])
        }

        # Days that could be cooked from the pantry as it is, and the recipes that could not, which the API
        # layer hands to the what-if explorer to find the fewest things to buy.
        needs_shopping = [d for d in planned if not d["can_cook"]]
        skip = skip_evidence(meal_dates, today)
        skip_dates = {WEEKDAY_NAMES[w]: w for w in skip.weekdays_never}
        for plan_day in plan_days:
            weekday = date.fromisoformat(plan_day["date"]).weekday()
            if plan_day["state"] == "planned" and not plan_day["locked"] and weekday in skip.weekdays_never:
                plan_day["skip_suggested"] = (
                    f"You haven't cooked on a {WEEKDAY_NAMES[weekday]} in the last "
                    f"{skip.window_days // 7} weeks."
                )

        return {
            "days": plan_days,
            "start_date": start.isoformat(),
            "today": today.isoformat(),
            "timezone": timezone or "UTC",
            "grocery_list": grocery_list,
            "total_distinct_ingredients": len(all_missing),
            "shared_ingredient_count": len(overlap["shared_ingredients"]),
            "nutrition_summary": summarize_week(eating),
            "leftover_notices": leftover_plan.notices,
            "already_have": overlap["already_have"],
            "shared_ingredients": overlap["shared_ingredients"],
            "purchases_saved": overlap["purchases_saved"],
            "plan_status": "partial" if schedule.unfilled else "complete",
            "unfilled_days": [
                {"day_index": i, "date": (start + timedelta(days=i)).isoformat()} for i in schedule.unfilled
            ],
            "relaxations": relaxations,
            "readiness": {
                "planned_days": len(planned),
                "cookable_days": len(planned) - len(needs_shopping),
                "needs_shopping_days": [d["day_index"] for d in needs_shopping],
            },
            "readiness_context": {
                # Only days short of an ingredient: a day that merely runs out is not unlocked by one.
                "recipe_ids": [
                    d["recipe_id"] for d in needs_shopping if not presence_cookable[d["day_index"]]
                ][:30],
                "pantry_names": pantry_names,
                "dietary_restrictions": merged_restrictions,
                "avoid_terms": fit_terms(avoid_ingredients, "avoid"),
                "disliked_terms": fit_terms(disliked, "disliked"),
                "servings": servings,
            },
            "skip_days": {
                "enough_history": skip.enough_history,
                "meals_logged": skip.meals_logged,
                "weeks_covered": skip.weeks_covered,
                "window_days": skip.window_days,
                "min_meals": skip.min_meals,
                "min_weeks": skip.min_weeks,
                "never_cooked": list(skip_dates),
            },
            "pantry_fingerprint": _pantry_fingerprint(pantry_names),
            "pantry_size": len(set(pantry_names)),
            "wall_clock_seconds": round(time.monotonic() - started_at, 2),
            "trace_id": trace_id,
            # When this plan was worked out against the pantry (UTC). The grocery list uses it to tell whether
            # a purchase made since is already counted in the shopping list below.
            "evaluated_at": datetime.now(UTC).isoformat(),
        }

    if manager is not None:
        result = await _run(manager)
    else:
        async with MCPClientManager() as owned_manager:
            result = await _run(owned_manager)

    logger.info(
        "meal_plan_finished",
        trace_id=trace_id,
        wall_clock_seconds=result["wall_clock_seconds"],
        total_distinct_ingredients=result["total_distinct_ingredients"],
        shared_ingredient_count=result["shared_ingredient_count"],
    )
    return result
