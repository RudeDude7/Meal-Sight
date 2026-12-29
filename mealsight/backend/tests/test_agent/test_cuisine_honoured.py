"""A cuisine the user named is answered or honestly refused, never quietly swapped for another."""

from __future__ import annotations

from typing import Any, cast

import pytest
from langgraph.runtime import Runtime

from mealsight.agent.context import AgentContext
from mealsight.agent.mcp_client import MCPClientManager, ToolCallResult
from mealsight.agent.nodes.match_rank import match_rank
from mealsight.agent.nodes.search_recipes import search_recipes
from mealsight.agent.request_audit import request_notes
from mealsight.agent.state import MealSightState
from tests.corpus import requires_seeded_corpus
from tests.test_agent.test_nodes import _recipe, _unified

FAJITAS = _recipe("fajitas", name="Chickpea Fajitas", cuisine="Mexican", cook_time_minutes=22)
PANCAKES = _recipe("pancakes", name="Polskie Nalesniki", cuisine="Polish", cook_time_minutes=30)


class CuisineMCP:
    """search_recipes answers by cuisine (a Mexican pool, an any-cuisine one); match_ingredients by recipe."""

    def __init__(
        self,
        pools: dict[str | None, list[dict[str, Any]]],
        cookable: set[str],
        total: dict[str | None, int] | None = None,
    ) -> None:
        self.pools, self.cookable, self.total = pools, cookable, total or {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self, server: str, tool_name: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        arguments = arguments or {}
        self.calls.append((server, tool_name, arguments))
        if tool_name == "search_recipes":
            pool = self.pools.get(arguments.get("cuisine"), [])
            return ToolCallResult(
                success=True,
                data={"results": pool, "total_matched": self.total.get(arguments.get("cuisine"), len(pool))},
            )
        if tool_name == "match_ingredients":
            rid = str(arguments["recipe_id"])
            return ToolCallResult(
                success=True,
                data={
                    "match_score": 1.0 if rid in self.cookable else 0.5,
                    "can_cook": rid in self.cookable,
                    "matched_items": [],
                    "missing_items": []
                    if rid in self.cookable
                    else [{"name": "tortilla", "importance": "critical"}],
                    "critical_missing": [] if rid in self.cookable else ["tortilla"],
                    "ingredients": [],
                },
            )
        return ToolCallResult(success=False, error="unconfigured")

    def get_call_log(self) -> list[dict[str, Any]]:
        return []


def _rt(mcp: CuisineMCP) -> Runtime[AgentContext]:
    return Runtime(context=AgentContext(mcp=cast(MCPClientManager, mcp)))


def _state(**unified: Any) -> MealSightState:
    return {
        "unified_request": _unified(
            cuisine_preference="Mexican", dietary_restrictions=["vegetarian"], **unified
        ),
        "context_signals": {"meal_type": "dinner"},
        "stream_messages": [],
    }


async def test_a_cuisine_with_nothing_cookable_is_kept_and_the_best_alternative_is_set_aside() -> None:
    mcp = CuisineMCP({"Mexican": [FAJITAS], None: [PANCAKES]}, cookable={"pancakes"})
    result = await search_recipes(_state(), _rt(mcp))

    assert result["recipe_candidates"] == [FAJITAS]  # the closest Mexican recipe, not the Polish one
    assert (
        result["cuisine_outcome"]["status"] == "uncookable"
        and result["cuisine_outcome"]["asked"] == "Mexican"
    )
    assert result["alternative_candidates"] == [PANCAKES]
    assert any("keeping Mexican" in m for m in result["stream_messages"])
    assert not any("dropping the Mexican" in m for m in result["stream_messages"])
    searches = [args for _s, tool, args in mcp.calls if tool == "search_recipes"]
    assert [a["cuisine"] for a in searches if a["cuisine"] is None] == [None]  # only the alternative's search


async def test_the_meal_type_guess_is_still_dropped_where_it_stood_in_the_way() -> None:
    mcp = CuisineMCP({"Mexican": [FAJITAS], None: [PANCAKES]}, cookable={"pancakes"})
    result = await search_recipes(_state(), _rt(mcp))
    assert any("too few to filter on" in m for m in result["stream_messages"])  # the thin-pool drop
    searches = [args for _s, tool, args in mcp.calls if tool == "search_recipes"]
    assert searches[0]["meal_type"] == ["main", "side"]
    assert all(a["meal_type"] is None for a in searches[1:])


async def test_a_cookable_cuisine_is_honoured_with_no_alternative() -> None:
    mcp = CuisineMCP({"Mexican": [FAJITAS], None: [PANCAKES]}, cookable={"fajitas", "pancakes"})
    result = await search_recipes(_state(), _rt(mcp))
    assert result["recipe_candidates"] == [FAJITAS]
    assert result["cuisine_outcome"]["status"] == "met"
    assert "alternative_candidates" not in result


async def test_a_cuisine_with_no_recipe_under_the_restrictions_is_dropped_in_its_own_words() -> None:
    mcp = CuisineMCP({"Mexican": [], None: [PANCAKES]}, cookable={"pancakes"})
    result = await search_recipes(_state(), _rt(mcp))
    assert result["recipe_candidates"] == [PANCAKES]
    assert result["cuisine_outcome"]["status"] == "empty"
    note = next(m for m in result["stream_messages"] if "nothing to honour" in m)
    assert (
        "No Mexican recipe fits your dietary restrictions" in note and "dropping the Mexican cuisine" in note
    )
    assert not any("Still nothing — dropping" in m for m in result["stream_messages"])


async def test_a_stated_cook_time_still_stretches_and_the_cuisine_is_kept() -> None:
    class TimeMCP(CuisineMCP):
        async def call_tool(
            self,
            server: str,
            tool_name: str,
            arguments: dict[str, Any] | None = None,
            *,
            required: bool = True,
        ) -> ToolCallResult:
            if tool_name == "search_recipes" and (arguments or {}).get("max_cook_time") == 15:
                self.calls.append((server, tool_name, arguments or {}))
                return ToolCallResult(success=True, data={"results": [], "total_matched": 0})
            return await super().call_tool(server, tool_name, arguments, required=required)

    mcp = TimeMCP({"Mexican": [FAJITAS], None: [PANCAKES]}, cookable={"pancakes"})
    result = await search_recipes(_state(max_cook_time_minutes=15), _rt(mcp))
    assert result["cook_time_relaxed_to"] == 22
    assert result["recipe_candidates"] == [FAJITAS]
    assert any("raising the cook-time limit from 15 to 22" in m for m in result["stream_messages"])


async def test_the_viability_check_gets_the_full_restriction_list() -> None:
    mcp = CuisineMCP({"Mexican": [FAJITAS], None: [PANCAKES]}, cookable={"fajitas"})
    await search_recipes(_state(), _rt(mcp))
    first = next(args for _s, tool, args in mcp.calls if tool == "match_ingredients")
    assert first["dietary_restrictions"] == ["vegetarian"]


async def test_match_rank_names_the_best_cookable_alternative_beside_the_closest_match() -> None:
    mcp = CuisineMCP({}, cookable={"pancakes"})
    state: MealSightState = {
        "unified_request": _unified(cuisine_preference="Mexican"),
        "recipe_candidates": [FAJITAS],
        "alternative_candidates": [PANCAKES],
        "stream_messages": [],
    }
    update = await match_rank(state, _rt(mcp))
    assert [r["name"] for r in update["matched_recipes"]] == ["Chickpea Fajitas"]
    assert update["matched_recipes"][0]["can_cook"] is False
    assert update["escape_alternative"]["name"] == "Polskie Nalesniki"
    assert update["escape_alternative"]["recipe_id"] == "pancakes"


async def test_no_alternative_is_offered_when_nothing_else_is_cookable_either() -> None:
    mcp = CuisineMCP({}, cookable=set())
    state: MealSightState = {
        "unified_request": _unified(cuisine_preference="Mexican"),
        "recipe_candidates": [FAJITAS],
        "alternative_candidates": [PANCAKES],
        "stream_messages": [],
    }
    assert "escape_alternative" not in await match_rank(state, _rt(mcp))


# --- what the page says (the real 250-recipe corpus) ----------------------------------------------------


def _audit_state(status: str, asked: str, filters: list[str], **extra: Any) -> MealSightState:
    return {
        "unified_request": _unified(
            cuisine_preference=asked, dietary_restrictions=["vegetarian", "nut-free"]
        ),
        "cuisine_outcome": {"asked": asked, "status": status, "dietary_filters": filters},
        "stream_messages": [],
        **extra,
    }  # type: ignore[typeddict-item]


@requires_seeded_corpus
async def test_the_about_your_request_block_names_the_cuisine_and_how_thin_the_pool_is() -> None:
    notes = await request_notes(_audit_state("uncookable", "Mexican", ["vegetarian", "nut_free"]))
    assert notes[0] == (
        "You asked for Mexican cuisine. Nothing Mexican that fits your dietary profile can be cooked from "
        "your pantry, so this is the closest Mexican recipe, with what you would need to buy. Only 1 of 250 "
        "recipes is Mexican and fits your dietary profile."
    )


@requires_seeded_corpus
async def test_a_cuisine_that_exists_but_none_fits_reads_differently_from_one_the_collection_lacks() -> None:
    exists = await request_notes(_audit_state("empty", "Jamaican", ["vegetarian", "nut_free"]))
    lacks = await request_notes(_audit_state("empty", "Peruvian", ["vegetarian", "nut_free"]))
    assert exists[0].startswith(
        "You asked for Jamaican cuisine. 8 of 250 recipes are Jamaican, but none fits"
    )
    assert lacks[0].startswith("You asked for Peruvian cuisine, but the collection has no Peruvian recipes")
    assert exists[0] != lacks[0]


async def test_a_met_cuisine_adds_no_note() -> None:
    assert await request_notes(_audit_state("met", "Italian", ["vegetarian"])) == []


async def test_a_stretched_time_limit_is_said_when_there_is_no_cookable_result_to_say_it() -> None:
    state = _audit_state("met", "Mexican", [], cook_time_relaxed_to=22)
    state["unified_request"] = _unified(cuisine_preference="Mexican", max_cook_time_minutes=15)
    notes = await request_notes(state)
    assert "You asked for 15 minutes or less; nothing fit, so the limit was raised to 22 minutes." in notes


@pytest.mark.parametrize("status", ["uncookable", "empty"])
async def test_the_cuisine_line_comes_first(status: str) -> None:
    notes = await request_notes(_audit_state(status, "Mexican", ["vegetarian"]))
    assert notes and notes[0].startswith("You asked for Mexican cuisine")


# --- the closest-match advice -------------------------------------------------------------------------------


class _Asked:
    stated_max_cook_time_minutes = None
    cuisine_preference = "Mexican"


CLOSEST = [{"name": "Chickpea Fajitas", "missing_items": [{"name": "red onion"}, {"name": "cilantro"}]}]


def test_a_kept_cuisine_is_not_told_to_relax_and_is_offered_the_dish_that_can_be_cooked_now() -> None:
    from mealsight.agent.nodes.reason import _no_cookable_explanation

    text = _no_cookable_explanation(
        CLOSEST,
        _Asked(),
        cuisine_outcome={"asked": "Mexican", "status": "uncookable"},
        alternative={"name": "Polskie Nalesniki"},
    )["explanation"]
    assert "relax" not in text and "cuisine" not in text
    assert text.endswith(
        "Buy those, or cook Polskie Nalesniki now, which you can already make with what you have."
    )


def test_a_kept_cuisine_with_no_alternative_just_says_to_buy() -> None:
    from mealsight.agent.nodes.reason import _no_cookable_explanation

    text = _no_cookable_explanation(
        CLOSEST, _Asked(), cuisine_outcome={"asked": "Mexican", "status": "uncookable"}
    )["explanation"]
    assert text.endswith("it needs red onion, cilantro. Buy those.")


def test_relaxing_is_still_offered_where_it_is_a_real_option() -> None:
    from mealsight.agent.nodes.reason import _no_cookable_explanation

    # A cuisine whose outcome was not "kept", and a stated time limit that a kept cuisine leaves relaxable.
    plain = _no_cookable_explanation(CLOSEST, _Asked())["explanation"]
    assert "relax your cuisine preference" in plain

    class _Timed(_Asked):
        stated_max_cook_time_minutes = 15

    timed = _no_cookable_explanation(
        CLOSEST, _Timed(), cuisine_outcome={"asked": "Mexican", "status": "uncookable"}
    )["explanation"]
    assert "relax your cook-time limit" in timed and "cuisine" not in timed
