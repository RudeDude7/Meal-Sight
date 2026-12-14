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
from datetime import date, timedelta
from typing import Any

from mealsight.agent.grocery_feed import grocery_ingredients
from mealsight.agent.mcp_client import MCPClientManager
from mealsight.config.settings import settings
from mealsight.matching.avoid import ingredient_hits as avoid_ingredient_hits
from mealsight.matching.cuisine import lookup_cuisine_score
from mealsight.matching.diet import split_restrictions, violated_ingredient_restrictions
from mealsight.matching.normalize import normalize_ingredient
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
    manager: MCPClientManager, timezone: str | None = None
) -> tuple[list[str], dict[str, int], dict[str, float], list[str], list[str], list[dict[str, Any]]]:
    """The pantry, what is expiring, and the saved profile. `timezone` is the viewer's IANA zone, so
    "expiring" counts days on the same calendar the Pantry page shows (UTC when omitted)."""
    tz_args: dict[str, Any] = {"timezone": timezone} if timezone else {}
    pantry_result, expiring_result, profile_result = await asyncio.gather(
        manager.call_tool("pantry_manager", "get_pantry", tz_args),
        manager.call_tool("pantry_manager", "flag_expiring", tz_args),
        manager.call_tool("user_intelligence", "get_user_profile", {}),
    )

    pantry_names: list[str] = []
    pantry_rows: list[dict[str, Any]] = []
    if pantry_result.success and isinstance(pantry_result.data, dict):
        pantry_names = usable_pantry_names(pantry_result.data.get("items", []))
        usable = set(pantry_names)
        pantry_rows = [r for r in pantry_result.data.get("items", []) if r.get("name") in usable]

    # name -> calendar days from today until it runs out (flag_expiring counts them in the viewer's zone).
    expiring_days: dict[str, int] = {}
    if expiring_result.success and isinstance(expiring_result.data, dict):
        usable_expiring, _waste = split_usable_and_waste(expiring_result.data.get("items", []))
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

    return pantry_names, expiring_days, cuisine_preferences, saved_restrictions, disliked, pantry_rows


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
) -> list[PlanCandidate]:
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
            "max_results": MAX_PLANNING_CANDIDATES,
            "pantry_ingredients": pantry_names,
        },
    )
    if not (search_result.success and isinstance(search_result.data, dict)):
        raise PlanConstraintsUnsatisfiable(0, "recipe search itself failed — no candidates to plan from.")
    results = search_result.data.get("results", [])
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
            "user_intelligence", "check_repetition", {"recipe_id": candidate.recipe_id}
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
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]:
    """Returns (missing_by_recipe entry for create_grocery_list,
    nutrition data or None). Scales each missing ingredient's own
    quantity from the recipe's real base servings to the plan's target
    servings — a plain float scale, not scaled display-string
    round-tripping (scale_recipe's own quantity_display is formatted
    for a human to read, not for create_grocery_list's numeric field)."""
    recipe_result = await manager.call_tool("recipe_engine", "get_recipe", {"recipe_id": day.recipe_id})
    missing_ingredients: list[dict[str, Any]] = []
    if recipe_result.success and isinstance(recipe_result.data, dict):
        servings_base = recipe_result.data.get("servings_base") or 1
        scale = servings / servings_base if servings_base else 1.0
        by_name = {
            normalize_ingredient(ing["name"]): ing
            for ing in recipe_result.data.get("ingredients", [])
            if isinstance(ing, dict) and ing.get("name")
        }
        for name in day.missing_ingredient_names:
            source = by_name.get(normalize_ingredient(name))
            quantity = source.get("quantity") if source else None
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
                    "quantity": quantity * scale if quantity is not None else None,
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
            quantity = source.get("quantity") if source else None
            missing_ingredients.append(
                {
                    "name": covered.name,
                    "quantity": quantity * scale if quantity is not None else None,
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

    grocery_entry = {
        "recipe_id": day.recipe_id,
        "recipe_name": day.name,
        "missing_ingredients": missing_ingredients,
        "day": date_text,
    }
    return grocery_entry, nutrition_data, sufficiency


def _nutrition_summary(nutrition_by_day: list[dict[str, Any] | None]) -> dict[str, Any]:
    fields = ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg")
    totals = dict.fromkeys(fields, 0.0)
    covered = [n for n in nutrition_by_day if n is not None]
    for entry in covered:
        for field in fields:
            value = entry.get(field)
            if isinstance(value, (int, float)):
                totals[field] += float(value)

    days_total = len(nutrition_by_day)
    days_covered = len(covered)
    coverage_note = (
        f"calculated from {days_covered} of {days_total} day(s) — the rest had no nutrition data available"
        if days_covered < days_total
        else f"calculated from all {days_total} day(s)"
    )
    return {
        "total_calories": totals["calories"],
        "total_protein_g": totals["protein_g"],
        "total_carbs_g": totals["carbs_g"],
        "total_fat_g": totals["fat_g"],
        "total_fiber_g": totals["fiber_g"],
        "total_sodium_mg": totals["sodium_mg"],
        "days_with_nutrition": days_covered,
        "days_total": days_total,
        "coverage_note": coverage_note,
    }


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


def _done_day(index: int, date_text: str, candidate: PlanCandidate, servings: int) -> dict[str, Any]:
    return {
        "day_index": index,
        "date": date_text,
        "state": "done",
        "locked": True,
        "recipe_id": candidate.recipe_id,
        "recipe_name": candidate.name,
        "cuisine": candidate.cuisine,
        "servings": servings,
    }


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

    Raises PlanConstraintsUnsatisfiable — never returns a plan with an open day left unfilled — when the
        given constraints genuinely cannot be filled honestly (see build_schedule's own docstring for
        exactly when this fires; its day_index names the day) or ValueError for a bad
        days/servings/day_specs.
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
        ) = await _gather_context(active_manager, timezone)
        disliked = list(dict.fromkeys([*disliked, *(disliked_ingredients or [])]))
        merged_restrictions = list(
            dict.fromkeys([*(r.lower().replace("_", "-") for r in dietary_restrictions), *saved_restrictions])
        )

        fixed: dict[int, PlanCandidate] = {}
        conflicts_by_day: dict[int, list[str]] = {}
        unavailable: dict[int, PlanDaySpec] = {}
        done_known: dict[int, PlanCandidate] = {}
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
        open_days = [i for i, spec in enumerate(specs) if spec.state == "open"]
        candidates: list[PlanCandidate] = []
        if open_days:
            candidates = await _build_candidates(
                active_manager,
                merged_restrictions,
                max_cook_time_minutes,
                avoid_ingredients,
                pantry_names,
                expiring_days,
                cuisine_preferences,
                disliked,
            )
        # A day whose locked recipe no longer exists is neither planned nor open: it is reported as
        # such, and the user decides (swap it, or remove it). Treating it as off for scheduling
        # keeps it from being refilled.
        schedule = build_schedule(
            candidates,
            days,
            settings.max_same_protein_per_week,
            enable_overlap_bonus=use_overlap_optimization,
            fixed=fixed,
            off_days={*off_days, *unavailable, *done_unknown},
            excluded_recipe_ids=exclude_recipe_ids or [],
            start_offset_days=start_offset,
        )

        missing_by_recipe = []
        nutrition_by_day = []
        by_index: dict[int, dict[str, Any]] = {}
        for day in schedule.days:
            date_text = (start + timedelta(days=day.day_index)).isoformat()
            if day.day_index in done_known:
                by_index[day.day_index] = _done_day(
                    day.day_index, date_text, done_known[day.day_index], servings
                )
                continue
            grocery_entry, nutrition_data, sufficiency = await _enrich_day(
                active_manager, day, servings, date_text, pantry_rows
            )
            missing_by_recipe.append(grocery_entry)
            nutrition_by_day.append(nutrition_data)
            by_index[day.day_index] = {
                "day_index": day.day_index,
                "date": (start + timedelta(days=day.day_index)).isoformat(),
                "state": "planned",
                "locked": day.locked,
                "recipe_id": day.recipe_id,
                "recipe_name": day.name,
                "cuisine": day.cuisine,
                "protein_type": day.protein_type,
                "servings": servings,
                "match_score": day.match_score,
                "can_cook": day.can_cook,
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
                    "servings": servings,
                }
            elif index in off_days:
                by_index[index] = {"day_index": index, "date": date_text, "state": "off", "locked": False}
        plan_days = [by_index[i] for i in range(days)]
        planned = [d for d in plan_days if d["state"] == "planned"]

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
        all_missing = set(overlap["buy_names"])

        return {
            "days": plan_days,
            "start_date": start.isoformat(),
            "today": today.isoformat(),
            "timezone": timezone or "UTC",
            "grocery_list": grocery_list,
            "total_distinct_ingredients": len(all_missing),
            "shared_ingredient_count": len(overlap["shared_ingredients"]),
            "nutrition_summary": _nutrition_summary(nutrition_by_day),
            "already_have": overlap["already_have"],
            "shared_ingredients": overlap["shared_ingredients"],
            "purchases_saved": overlap["purchases_saved"],
            "pantry_fingerprint": _pantry_fingerprint(pantry_names),
            "pantry_size": len(set(pantry_names)),
            "wall_clock_seconds": round(time.monotonic() - started_at, 2),
            "trace_id": trace_id,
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
