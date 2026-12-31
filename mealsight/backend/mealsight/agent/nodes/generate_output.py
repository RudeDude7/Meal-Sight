"""generate_output — builds the concrete, actionable artifacts around
top_recommendation and assembles final_response, the text a person
actually reads.

When a recipe was chosen (top_recommendation["available"] is True):
get_recipe (full ingredients/steps), scale_recipe (sized to the
requested servings — unified_request.servings, falling back to the
recipe's own servings_base when the user never stated one),
find_substitutions for whatever's still missing and not already
resolved by match_rank's own table-driven substitutable_items, and
pantry_manager's create_grocery_list for whatever's genuinely missing.
nutrition_info is NOT recalculated here — match_rank (node 7) already
computed it, per-serving, for this exact recipe; reusing it avoids a
redundant MCP call.

When nothing was cookable (top_recommendation["available"] is False):
no scale_recipe/get_recipe call at all — there's no chosen recipe to
scale — but still builds a grocery list, for the CLOSEST candidate
match_rank/reason already identified, so reason's own shopping-list
explanation comes with something the user can actually act on rather
than just a naming of what's missing.

IMPORTANT boundary this node respects: remove_items is never called
here, or anywhere in this graph. The pantry is only ever deducted after
cooking is actually confirmed, through a separate, later, user-
confirmed flow outside this graph entirely — the same boundary
record_outcome (node 10, formerly log_learn) respects for log_meal.

Every real MCP step here is independently wrapped so one failing never
blocks the others, and final_response is built from whatever succeeded
— this node's own contract is the same "never raise, always return
something usable" every node in this graph already follows.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from mealsight.agent.context import AgentContext
from mealsight.agent.grocery_feed import grocery_ingredients as _grocery_ingredients
from mealsight.agent.reasoning_facts import is_lower_bound
from mealsight.agent.state import MealSightState
from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.sufficiency import check_sufficiency
from mealsight.utils.logging import get_logger
from mealsight.utils.plurals import count_noun

logger = get_logger("mealsight.agent.nodes.generate_output")

NODE_NAME = "generate_output"

# How many still-missing ingredients get an explicit find_substitutions
# lookup — capped so one very sparse pantry doesn't turn into a dozen
# extra MCP calls for one response.
SUBSTITUTION_LOOKUP_LIMIT = 5

_DIMENSION_LABELS: dict[str, str] = {
    "ingredient_match_reasoning": "Ingredients",
    "freshness_reasoning": "Freshness",
    "nutrition_reasoning": "Nutrition",
    "variety_reasoning": "Variety",
    "context_reasoning": "Context",
    "taste_reasoning": "Taste",
}


def _find_matched_entry(matched_recipes: list[dict[str, Any]], recipe_id: str) -> dict[str, Any] | None:
    for entry in matched_recipes:
        if entry.get("recipe_id") == recipe_id:
            return entry
    return None


def _build_matched_ingredients(
    matched_entry: dict[str, Any] | None, scaled: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """The subset of the SCALED recipe's own ingredients (name,
    quantity_display, unit) that match_rank's own match_ingredients call
    already confirmed are actually on hand — cross-referenced by
    normalized name, since matched_items holds match_rank's own
    CANONICAL names (post normalize+synonym) while scaled_recipe holds
    the recipe's own raw ingredient names ("Udon Noodles", not "udon
    noodle"). Returns [] whenever either input is missing — a caller
    that can't build this list gets nothing to show, not a guess."""
    matched_items = (matched_entry or {}).get("matched_items") or []
    # Both spellings: the canonical name ("all purpose flour") and the recipe's own line ("Flour"),
    # since the scaled recipe only carries the recipe's own spelling and a synonym can map the two
    # apart. Without the second, an ingredient the user HAS would be listed as missing.
    matched_names = {
        normalize_ingredient(str(name))
        for item in matched_items
        if isinstance(item, dict)
        for name in (item.get("name"), item.get("recipe_name"))
        if name
    }
    if not matched_names:
        return []

    result: list[dict[str, Any]] = []
    for ingredient in (scaled or {}).get("ingredients") or []:
        name = ingredient.get("name")
        if name and normalize_ingredient(name) in matched_names:
            result.append(
                {
                    "name": name,
                    "quantity_display": ingredient.get("quantity_display"),
                    "unit": ingredient.get("unit"),
                }
            )
    return result


def _sufficiency(
    state: MealSightState,
    detail: dict[str, Any] | None,
    matched_entry: dict[str, Any] | None,
    servings: int,
) -> dict[str, Any] | None:
    """Is there enough of what the pantry has, at the servings being cooked? A display signal only: it is not
    consulted by can_cook, the score or the ranking. None when the inputs are not there (no recipe detail, no
    match, or a pantry that was not read this run), never a guess."""
    pantry_rows = state.get("pantry_items")
    if not detail or not matched_entry or not pantry_rows:
        return None
    try:
        result = check_sufficiency(
            detail.get("ingredients") or [],
            matched_entry.get("matched_items") or [],
            pantry_rows,
            servings=servings,
            servings_base=detail.get("servings_base"),
        )
    except Exception:
        logger.error("generate_output_sufficiency_failed", exc_info=True)
        return None
    return result.model_dump(mode="json")


async def _fetch_get_recipe(runtime: Runtime[AgentContext], recipe_id: str) -> dict[str, Any] | None:
    result = await runtime.context.mcp.call_tool("recipe_engine", "get_recipe", {"recipe_id": recipe_id})
    if result.success and isinstance(result.data, dict) and "error" not in result.data:
        return result.data
    logger.warning("generate_output_get_recipe_failed", recipe_id=recipe_id, error=result.error)
    return None


async def _fetch_scale_recipe(
    runtime: Runtime[AgentContext], recipe_id: str, target_servings: int
) -> dict[str, Any] | None:
    result = await runtime.context.mcp.call_tool(
        "recipe_engine", "scale_recipe", {"recipe_id": recipe_id, "target_servings": target_servings}
    )
    if result.success and isinstance(result.data, dict) and "error" not in result.data:
        return result.data
    logger.warning("generate_output_scale_recipe_failed", recipe_id=recipe_id, error=result.error)
    return None


async def _fetch_substitutions(
    runtime: Runtime[AgentContext],
    missing_items: list[Any],
    already_substituted: set[str],
    dietary_restrictions: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Ideas for what is still missing. The user's dietary restrictions are passed on so a substitute that
    breaks one is never offered (the same filter the matcher applies to the substitutes it considers)."""
    restrictions = list(dietary_restrictions or [])
    candidates = [
        item
        for item in missing_items
        if isinstance(item, dict) and item.get("name") and item["name"] not in already_substituted
    ][:SUBSTITUTION_LOOKUP_LIMIT]

    suggestions: list[dict[str, Any]] = []
    for item in candidates:
        result = await runtime.context.mcp.call_tool(
            "recipe_engine",
            "find_substitutions",
            {
                "ingredient_name": item["name"],
                "reason": "dietary" if restrictions else "unavailable",
                "dietary_restrictions": restrictions,
            },
        )
        if result.success and isinstance(result.data, dict) and "error" not in result.data:
            # The substitution table is small (24 ingredients). A lookup that finds nothing is not a result
            # worth showing: an entry with no suggestions would render a name with an empty list under it.
            if result.data.get("suggestions"):
                suggestions.append(result.data)
        else:
            logger.warning(
                "generate_output_find_substitutions_failed", ingredient=item["name"], error=result.error
            )
    return suggestions


async def _fetch_grocery_list(
    runtime: Runtime[AgentContext], recipe_id: str, recipe_name: str, entry: dict[str, Any] | None
) -> dict[str, Any] | None:
    ingredients = _grocery_ingredients(entry)
    if not ingredients:
        return None

    result = await runtime.context.mcp.call_tool(
        "pantry_manager",
        "create_grocery_list",
        {
            "missing_by_recipe": [
                {"recipe_id": recipe_id, "recipe_name": recipe_name, "missing_ingredients": ingredients}
            ]
        },
    )
    if result.success and isinstance(result.data, dict) and "error" not in result.data:
        return result.data
    logger.warning("generate_output_create_grocery_list_failed", recipe_id=recipe_id, error=result.error)
    return None


def _ingredient_line(quantity: Any, unit: Any, name: Any, notes: Any = None) -> str:
    """One "- 2 tbsp Olive Oil (plus drizzle)" line. A missing quantity, unit or note is left out, never
    printed as the word "None": .get(key, default) only supplies the default for an ABSENT key, and a scaled
    ingredient with no quantity carries the key with the value None."""
    parts = [str(part) for part in (quantity, unit, name) if part not in (None, "")]
    line = "- " + " ".join(parts)
    extras = [str(n) for n in (notes or []) if n]
    return f"{line} ({'; '.join(extras)})" if extras else line


def _format_dimension_reasoning(reasoning: dict[str, Any] | None) -> str:
    if not reasoning:
        return ""
    lines = []
    for key, label in _DIMENSION_LABELS.items():
        dimension = reasoning.get(key)
        if isinstance(dimension, dict) and dimension.get("applies"):
            lines.append(f"- {label}: {dimension.get('reasoning')}")
    return "\n".join(lines)


def _format_grocery_list(grocery_list: dict[str, Any] | None) -> list[str]:
    if not grocery_list:
        return []
    lines = ["", "Grocery list:"]
    for section in grocery_list.get("sections") or []:
        lines.append(f"{section.get('section', 'Other')}:")
        for item in section.get("items") or []:
            lines.append(f"  - {item.get('name')}")
            if item.get("covered_note"):
                lines.append(f"      {item['covered_note']}")
    return lines


def _format_available_response(
    *,
    detail: dict[str, Any] | None,
    scaled: dict[str, Any] | None,
    nutrition_info: dict[str, Any] | None,
    matched_entry: dict[str, Any] | None,
    substitutions: list[dict[str, Any]],
    grocery_list: dict[str, Any] | None,
    top_recommendation: dict[str, Any],
    target_servings: int,
) -> str:
    name = (detail or {}).get("name") or (matched_entry or {}).get("name") or "the recommended recipe"
    lines = [f"# {name}"]

    cook_time = (scaled or {}).get("cook_time_minutes") or (detail or {}).get("cook_time_minutes")
    if cook_time:
        note = f" ({scaled.get('cook_time_note')})" if scaled and scaled.get("cook_time_adjusted") else ""
        lines.append(f"Cook time: {cook_time} minutes{note}")

    if scaled and scaled.get("ingredients"):
        lines.append(f"\nIngredients (for {scaled.get('target_servings', target_servings)} servings):")
        for ing in scaled["ingredients"]:
            lines.append(
                _ingredient_line(
                    ing.get("quantity_display"), ing.get("unit"), ing.get("name"), ing.get("notes")
                )
            )
    elif detail and detail.get("ingredients"):
        lines.append(f"\nIngredients (base recipe, {detail.get('servings_base')} servings):")
        for ing in detail["ingredients"]:
            lines.append(
                _ingredient_line(ing.get("quantity"), ing.get("unit"), ing.get("name"), ing.get("notes"))
            )

    if detail and detail.get("steps"):
        lines.append("\nSteps:")
        for i, step in enumerate(detail["steps"], start=1):
            lines.append(f"{i}. {step}")

    match_score = (matched_entry or {}).get("match_score")
    if match_score is not None:
        lines.append(f"\nIngredient match: {match_score}")

    missing = (matched_entry or {}).get("missing_items") or []
    if missing:
        names = ", ".join(str(m.get("name", m)) if isinstance(m, dict) else str(m) for m in missing)
        lines.append(f"Missing: {names}")

    substitutable = (matched_entry or {}).get("substitutable_items") or []
    if substitutable:
        subs_text = "; ".join(f"{s.get('substitute')} for {s.get('original')}" for s in substitutable)
        lines.append(f"Already-known substitutes: {subs_text}")

    # Only entries that actually have a suggestion: the header is never printed over nothing.
    suggested = [sub for sub in substitutions if sub.get("suggestions")]
    if suggested:
        lines.append("\nIf you're missing something, try:")
        for sub in suggested:
            top_pick = sub["suggestions"][0]
            lines.append(
                f"- {sub.get('ingredient')}: try {top_pick.get('substitute')} "
                f"({top_pick.get('flavor_impact')} flavor impact)"
            )

    if nutrition_info:
        coverage_note = nutrition_info.get("coverage_note", "")
        if nutrition_info.get("withheld"):
            lines.append(f"\n{coverage_note}")
        else:
            lead = "at least " if is_lower_bound(nutrition_info) else ""
            lines.append(
                f"\nNutrition (per serving): {lead}{nutrition_info.get('calories')} cal, "
                f"{lead}{nutrition_info.get('protein_g')}g protein, "
                f"{lead}{nutrition_info.get('carbs_g')}g carbs, "
                f"{lead}{nutrition_info.get('fat_g')}g fat. {coverage_note}"
            )

    lines.extend(_format_grocery_list(grocery_list))

    reasoning_text = _format_dimension_reasoning(top_recommendation.get("reasoning"))
    if reasoning_text:
        lines.append(f"\nWhy this recipe:\n{reasoning_text}")

    overall_summary = top_recommendation.get("overall_summary")
    if overall_summary:
        lines.append(f"\n{overall_summary}")

    return "\n".join(lines)


def _format_unavailable_response(
    top_recommendation: dict[str, Any], grocery_list: dict[str, Any] | None
) -> str:
    explanation = top_recommendation.get("explanation", "No recommendation was reached this run.")
    lines = [explanation]
    if grocery_list:
        lines.append("\nTo make the closest option work, you'd need:")
        for section in grocery_list.get("sections") or []:
            for item in section.get("items") or []:
                lines.append(f"- {item.get('name')}")
                if item.get("covered_note"):
                    lines.append(f"    {item['covered_note']}")
    return "\n".join(lines)


async def _build_unavailable_response(
    state: MealSightState, runtime: Runtime[AgentContext], top_recommendation: dict[str, Any]
) -> dict[str, Any]:
    messages: list[str] = []
    grocery_list: dict[str, Any] | None = None
    closest_recipe: dict[str, Any] | None = None
    try:
        matched_recipes = state.get("matched_recipes") or []
        if matched_recipes:
            closest = matched_recipes[0]
            grocery_list = await _fetch_grocery_list(
                runtime,
                closest.get("recipe_id", ""),
                closest.get("name", "closest option"),
                closest,
            )
            if grocery_list:
                messages.append(f"[{NODE_NAME}] Built a grocery list for the closest option.")
                closest_recipe = {
                    "recipe_id": str(closest.get("recipe_id", "")),
                    "name": closest.get("name", "closest option"),
                    "match_score": closest.get("match_score"),
                }
    except Exception:
        logger.error("generate_output_unavailable_path_failed", exc_info=True)

    final_response = _format_unavailable_response(top_recommendation, grocery_list)
    messages.append(f"[{NODE_NAME}] Prepared a shopping list instead of a recommendation.")

    update: dict[str, Any] = {"final_response": final_response, "stream_messages": messages}
    if grocery_list:
        update["grocery_list"] = grocery_list
    if closest_recipe:
        update["closest_recipe"] = closest_recipe
    return update


async def _build_available_response(
    state: MealSightState, runtime: Runtime[AgentContext], top_recommendation: dict[str, Any]
) -> dict[str, Any]:
    messages: list[str] = []
    recipe_id = top_recommendation.get("recipe_id", "")
    matched_entry = _find_matched_entry(state.get("matched_recipes") or [], recipe_id)
    unified = state.get("unified_request")

    detail: dict[str, Any] | None = None
    try:
        detail = await _fetch_get_recipe(runtime, recipe_id)
        if detail:
            messages.append(f"[{NODE_NAME}] Got the full recipe for {detail.get('name', recipe_id)}.")
    except Exception:
        logger.error("generate_output_get_recipe_unexpected_failure", exc_info=True)

    target_servings = 0
    if unified is not None and unified.servings:
        target_servings = unified.servings
    elif detail is not None and detail.get("servings_base"):
        target_servings = detail["servings_base"]
    target_servings = target_servings or 1

    scaled: dict[str, Any] | None = None
    try:
        scaled = await _fetch_scale_recipe(runtime, recipe_id, target_servings)
        if scaled:
            messages.append(f"[{NODE_NAME}] Scaled the recipe to {count_noun(target_servings, 'serving')}.")
    except Exception:
        logger.error("generate_output_scale_recipe_unexpected_failure", exc_info=True)

    missing_items = (matched_entry or {}).get("missing_items") or []
    substitutable_items = (matched_entry or {}).get("substitutable_items") or []
    already_substituted = {
        str(s["original"]) for s in substitutable_items if isinstance(s, dict) and s.get("original")
    }

    substitutions: list[dict[str, Any]] = []
    try:
        substitutions = await _fetch_substitutions(
            runtime,
            missing_items,
            already_substituted,
            list(getattr(unified, "dietary_restrictions", None) or []),
        )
        if substitutions:
            messages.append(
                f"[{NODE_NAME}] Found substitution ideas for "
                f"{count_noun(len(substitutions), 'missing ingredient')}."
            )
    except Exception:
        logger.error("generate_output_find_substitutions_unexpected_failure", exc_info=True)

    grocery_list: dict[str, Any] | None = None
    try:
        recipe_name = (detail or matched_entry or {}).get("name", recipe_id)
        grocery_list = await _fetch_grocery_list(runtime, recipe_id, recipe_name, matched_entry)
        if grocery_list:
            messages.append(f"[{NODE_NAME}] Built a grocery list for what's missing.")
    except Exception:
        logger.error("generate_output_create_grocery_list_unexpected_failure", exc_info=True)

    nutrition_info = (matched_entry or {}).get("nutrition_info")
    matched_ingredients = _build_matched_ingredients(matched_entry, scaled)
    sufficiency = _sufficiency(state, detail, matched_entry, target_servings)

    final_response = _format_available_response(
        detail=detail,
        scaled=scaled,
        nutrition_info=nutrition_info,
        matched_entry=matched_entry,
        substitutions=substitutions,
        grocery_list=grocery_list,
        top_recommendation=top_recommendation,
        target_servings=target_servings,
    )
    messages.append(f"[{NODE_NAME}] Built the full response.")

    update: dict[str, Any] = {"final_response": final_response, "stream_messages": messages}
    if scaled:
        update["scaled_recipe"] = scaled
    if grocery_list:
        update["grocery_list"] = grocery_list
    if nutrition_info:
        update["nutrition_info"] = nutrition_info
    if matched_ingredients:
        update["matched_ingredients"] = matched_ingredients
    if sufficiency:
        update["sufficiency"] = sufficiency
    if substitutions:
        update["substitutions"] = substitutions
    return update


async def generate_output(state: MealSightState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    logger.info("node_started", node=NODE_NAME)

    if state.get("terminal"):
        logger.info("node_skipped", node=NODE_NAME, reason="terminal state")
        return {"stream_messages": [f"[{NODE_NAME}] Skipped — no usable input."]}

    top_recommendation = state.get("top_recommendation")
    if top_recommendation is None:
        logger.info("node_finished", node=NODE_NAME, reason="no top_recommendation")
        return {
            "final_response": "No recommendation was reached this run.",
            "stream_messages": [f"[{NODE_NAME}] Nothing to build a response from."],
        }

    try:
        if not top_recommendation.get("available"):
            result = await _build_unavailable_response(state, runtime, top_recommendation)
            logger.info("node_finished", node=NODE_NAME, available=False)
            return result

        result = await _build_available_response(state, runtime, top_recommendation)
        logger.info("node_finished", node=NODE_NAME, available=True)
        return result
    except Exception:
        logger.error("generate_output_unexpected_failure", exc_info=True)
        return {
            "final_response": top_recommendation.get("explanation")
            or top_recommendation.get("overall_summary")
            or "A recommendation was reached, but building the full response failed unexpectedly.",
            "stream_messages": [f"[{NODE_NAME}] Failed unexpectedly — showing a partial response."],
        }
