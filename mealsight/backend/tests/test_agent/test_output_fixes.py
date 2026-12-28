"""Regression tests for four defects found in one real recommendation: the word "None" in ingredient lines,
empty substitution entries, a context line quoting a different cook time than the header, and unified_request
missing from the API result."""

from __future__ import annotations

from typing import Any

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.nodes.generate_output import _ingredient_line, generate_output
from mealsight.agent.reasoning_facts import context_dimension
from mealsight.api.routers.recommend import _serialize_result
from mealsight.recipe_engine.scaling import scaled_cook_time
from tests.test_agent.test_nodes import (
    FakeMCP,
    _grocery_list,
    _recipe_detail,
    _runtime,
    _scaled_recipe,
    _unified,
)


def test_a_missing_quantity_is_left_out_not_printed_as_none() -> None:
    assert _ingredient_line(None, "handful", "Parsley") == "- handful Parsley"
    assert _ingredient_line(None, None, "Olive Oil") == "- Olive Oil"
    assert _ingredient_line("2", "tbsp", "Olive Oil", ["plus drizzle"]) == "- 2 tbsp Olive Oil (plus drizzle)"


async def _run_generate_output(substitution: dict[str, Any], scaled: dict[str, Any] | None = None) -> dict:
    mcp = FakeMCP(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=_recipe_detail()),
            ("recipe_engine", "scale_recipe"): ToolCallResult(success=True, data=scaled or _scaled_recipe()),
            ("recipe_engine", "find_substitutions"): ToolCallResult(success=True, data=substitution),
            ("pantry_manager", "create_grocery_list"): ToolCallResult(success=True, data=_grocery_list()),
        }
    )
    state: dict[str, Any] = {
        "top_recommendation": {"available": True, "recipe_id": "r1", "overall_summary": "Good pick."},
        "matched_recipes": [
            {
                "recipe_id": "r1",
                "name": "Test Recipe",
                "match_score": 0.6,
                "missing_items": [{"name": "garlic", "importance": "important"}],
                "substitutable_items": [],
            }
        ],
        "unified_request": _unified(servings=2),
        "stream_messages": [],
    }
    return await generate_output(state, _runtime(mcp))  # type: ignore[arg-type]


async def test_a_scaled_ingredient_without_a_quantity_renders_without_none() -> None:
    scaled = _scaled_recipe(
        ingredients=[
            {"name": "Parsley", "quantity_display": None, "unit": "handful", "importance": "optional"},
            {"name": "Olive Oil", "quantity_display": None, "unit": None, "importance": "important"},
        ]
    )
    result = await _run_generate_output(
        {"ingredient": "garlic", "suggestions": [], "excluded_count": 0}, scaled
    )
    assert "None" not in result["final_response"]
    assert "- handful Parsley" in result["final_response"]
    assert "- Olive Oil" in result["final_response"]


async def test_a_substitution_lookup_with_no_suggestions_is_dropped_everywhere() -> None:
    empty = {"ingredient": "garlic", "reason": "unavailable", "suggestions": [], "excluded_count": 0}
    result = await _run_generate_output(empty)
    assert result.get("substitutions", []) == []
    assert "If you're missing something" not in result["final_response"]


async def test_a_substitution_with_a_suggestion_is_kept_and_headed() -> None:
    found = {
        "ingredient": "butter",
        "reason": "unavailable",
        "suggestions": [
            {"substitute": "margarine", "ratio": "1:1", "flavor_impact": "minimal", "notes": None}
        ],
        "excluded_count": 0,
    }
    result = await _run_generate_output(found)
    assert [s["ingredient"] for s in result["substitutions"]] == ["butter"]
    assert "If you're missing something, try:" in result["final_response"]
    assert "margarine" in result["final_response"]


def test_the_context_line_and_the_header_quote_the_same_scaled_cook_time() -> None:
    # 52 min for 4 servings, cooked for 1: the header (scale_recipe) and the context line share this figure.
    scaled_minutes, note = scaled_cook_time(52, 4, 1)
    assert scaled_minutes == 34 and note is not None
    recipe = {"cook_time_minutes": 52, "servings_base": 4, "cuisine": "Spanish"}
    text = context_dimension(recipe, _unified(servings=1, max_cook_time_minutes=90), {})["reasoning"]
    assert "Takes about 34 min for your portion (an estimate; 52 min as written)" in text
    assert "52" in text  # named once, as the as-written time, not as the time it takes
    assert "Takes 52" not in text


def test_a_recipe_scaled_within_the_unadjusted_band_keeps_its_time() -> None:
    assert scaled_cook_time(40, 4, 3) == (40, None)
    assert scaled_cook_time(None, 4, 1) == (None, None)


def test_unified_request_is_in_the_api_result_as_plain_json() -> None:
    unified = _unified(servings=1, dietary_restrictions=["vegetarian"], protein_preference="tofu")
    result = _serialize_result({"unified_request": unified, "final_response": "ok"})  # type: ignore[arg-type]
    assert result["unified_request"]["dietary_restrictions"] == ["vegetarian"]  # type: ignore[index]
    assert result["unified_request"]["protein_preference"] == "tofu"  # type: ignore[index]
    assert result["final_response"] == "ok"


# --------------------------------------------------------------------
# is there enough of what the pantry has: shown, never a gate
# --------------------------------------------------------------------


async def _sufficiency_run(pantry_items: list[dict[str, Any]] | None) -> dict:
    detail = _recipe_detail(
        servings_base=4,
        ingredients=[
            {"name": "Eggs", "quantity": 3, "unit": None, "importance": "critical"},
            {"name": "Salt", "quantity": None, "unit": "tsp", "importance": "optional"},
        ],
    )
    mcp = FakeMCP(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=detail),
            ("recipe_engine", "scale_recipe"): ToolCallResult(success=True, data=_scaled_recipe()),
            ("pantry_manager", "create_grocery_list"): ToolCallResult(success=True, data=_grocery_list()),
        }
    )
    state: dict[str, Any] = {
        "top_recommendation": {"available": True, "recipe_id": "r1", "overall_summary": "Good pick."},
        "matched_recipes": [
            {
                "recipe_id": "r1",
                "name": "Test Recipe",
                "match_score": 1.0,
                "can_cook": True,
                "matched_items": [
                    {"name": "egg", "importance": "critical", "recipe_name": "Eggs"},
                    {"name": "salt", "importance": "optional", "recipe_name": "Salt"},
                ],
                "missing_items": [],
                "substitutable_items": [],
            }
        ],
        "unified_request": _unified(servings=4),
        "stream_messages": [],
    }
    if pantry_items is not None:
        state["pantry_items"] = pantry_items
    return await generate_output(state, _runtime(mcp))  # type: ignore[arg-type]


async def test_the_recommendation_lists_a_short_line_and_counts_what_was_not_checked() -> None:
    result = await _sufficiency_run(
        [{"name": "egg", "quantity": 1, "unit": None}, {"name": "salt", "quantity": 1, "unit": "container"}]
    )

    sufficiency = result["sufficiency"]
    assert [s["note"] for s in sufficiency["short"]] == ["Eggs: have 1 of 3"]
    assert (sufficiency["checked_count"], sufficiency["not_checked_count"]) == (1, 1)
    assert sufficiency["servings"] == 4


async def test_it_is_display_only_the_recommendation_itself_is_identical_with_or_without_it() -> None:
    short = await _sufficiency_run([{"name": "egg", "quantity": 1, "unit": None}])
    unchecked = await _sufficiency_run(None)

    assert short["sufficiency"]["short"]  # short ...
    assert short["final_response"] == unchecked["final_response"]  # ... and the recommendation is unchanged


async def test_without_a_pantry_read_there_is_no_claim_either_way() -> None:
    assert "sufficiency" not in await _sufficiency_run(None)


def test_the_signal_reaches_the_api_result() -> None:
    state: dict[str, Any] = {"sufficiency": {"servings": 2, "short": [], "checked_count": 0}}

    assert _serialize_result(state)["sufficiency"]["servings"] == 2  # type: ignore[arg-type]


async def test_the_substitution_display_is_asked_under_the_users_dietary_restrictions() -> None:
    """Found 2026-12-27: the lookup sent no restrictions, so the display offered almond milk to a nut-free
    user and the matcher's own filter was bypassed."""
    mcp = FakeMCP(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=_recipe_detail()),
            ("recipe_engine", "scale_recipe"): ToolCallResult(success=True, data=_scaled_recipe()),
            ("recipe_engine", "find_substitutions"): ToolCallResult(
                success=True, data={"ingredient": "garlic", "suggestions": [], "excluded_count": 0}
            ),
            ("pantry_manager", "create_grocery_list"): ToolCallResult(success=True, data=_grocery_list()),
        }
    )
    state: dict[str, Any] = {
        "top_recommendation": {"available": True, "recipe_id": "r1", "overall_summary": "Good pick."},
        "matched_recipes": [
            {
                "recipe_id": "r1",
                "name": "Test Recipe",
                "match_score": 0.6,
                "missing_items": [{"name": "milk", "importance": "important"}],
                "substitutable_items": [],
            }
        ],
        "unified_request": _unified(servings=2, dietary_restrictions=["nut-free", "dairy-free"]),
        "stream_messages": [],
    }

    await generate_output(state, _runtime(mcp))  # type: ignore[arg-type]

    call = next(args for server, tool, args in mcp.calls if tool == "find_substitutions")
    assert call["dietary_restrictions"] == ["nut-free", "dairy-free"]
    assert call["reason"] == "dietary"


async def test_with_no_restrictions_the_lookup_is_the_plain_unavailable_one() -> None:
    mcp = FakeMCP(
        {
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=_recipe_detail()),
            ("recipe_engine", "scale_recipe"): ToolCallResult(success=True, data=_scaled_recipe()),
            ("recipe_engine", "find_substitutions"): ToolCallResult(
                success=True, data={"ingredient": "garlic", "suggestions": [], "excluded_count": 0}
            ),
            ("pantry_manager", "create_grocery_list"): ToolCallResult(success=True, data=_grocery_list()),
        }
    )
    state: dict[str, Any] = {
        "top_recommendation": {"available": True, "recipe_id": "r1", "overall_summary": "Good pick."},
        "matched_recipes": [
            {
                "recipe_id": "r1",
                "name": "Test Recipe",
                "match_score": 0.6,
                "missing_items": [{"name": "garlic", "importance": "important"}],
                "substitutable_items": [],
            }
        ],
        "unified_request": _unified(servings=2),
        "stream_messages": [],
    }
    await generate_output(state, _runtime(mcp))  # type: ignore[arg-type]

    call = next(args for server, tool, args in mcp.calls if tool == "find_substitutions")
    assert call["dietary_restrictions"] == [] and call["reason"] == "unavailable"
