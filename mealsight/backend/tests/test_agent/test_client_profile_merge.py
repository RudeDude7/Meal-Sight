"""A browser-held profile travels the SAME merge path the server profile does (the merge node).

A stored restriction cannot be lost and an absent profile changes nothing. The last test runs the request
through the real seeded corpus to show the restriction actually filters recipes."""

from __future__ import annotations

import pytest

from mealsight.agent.nodes.merge import merge
from mealsight.config.settings import settings
from mealsight.db import get_recipe_db
from mealsight.matching.diet import split_restrictions
from mealsight.recipe_engine.search import search_recipes
from tests.test_agent.test_nodes import FakeMCP, _audio, _profile_response, _runtime, _text


def _mcp() -> FakeMCP:
    return FakeMCP({("user_intelligence", "get_user_profile"): _profile_response()})


async def test_a_stored_restriction_reaches_the_merged_request() -> None:
    state = {
        "text_result": _text(),
        "client_profile": {"dietary_restrictions": ["vegetarian"]},
        "stream_messages": [],
    }
    result = await merge(state, _runtime(_mcp()))  # type: ignore[arg-type]
    assert "vegetarian" in result["unified_request"].dietary_restrictions
    assert "vegetarian" in result["user_profile"]["dietary_restrictions"]


async def test_a_stored_restriction_is_not_lost_when_the_request_states_others() -> None:
    state = {
        "audio_result": _audio(dietary_restrictions=["gluten-free"]),
        "client_profile": {"dietary_restrictions": ["vegetarian"]},
        "stream_messages": [],
    }
    result = await merge(state, _runtime(_mcp()))  # type: ignore[arg-type]
    assert {"vegetarian", "gluten-free"} <= set(result["unified_request"].dietary_restrictions)


async def test_no_client_profile_leaves_behaviour_unchanged() -> None:
    plain = await merge({"audio_result": _audio(servings=None), "stream_messages": []}, _runtime(_mcp()))  # type: ignore[arg-type]
    empty = await merge(
        {"audio_result": _audio(servings=None), "client_profile": {}, "stream_messages": []},  # type: ignore[arg-type]
        _runtime(_mcp()),
    )
    assert plain["unified_request"] == empty["unified_request"]
    assert plain["user_profile"] == empty["user_profile"]
    assert plain["unified_request"].servings == 2  # the server default still fills it


async def test_stored_household_size_and_cook_time_are_soft_defaults_like_the_server_ones() -> None:
    state = {
        "audio_result": _audio(servings=None, max_cook_time_minutes=None),
        "client_profile": {"household_size": 5, "preferred_cook_time_minutes": 15},
        "stream_messages": [],
    }
    unified = (await merge(state, _runtime(_mcp())))["unified_request"]  # type: ignore[arg-type]
    assert unified.servings == 5
    assert unified.max_cook_time_minutes == 15
    assert unified.max_cook_time_is_default is True


@pytest.mark.skipif(not settings.recipes_db_path.exists(), reason="recipes.db has not been seeded yet")
async def test_a_stored_vegetarian_restriction_filters_the_real_corpus() -> None:
    state = {
        "text_result": _text(),
        "client_profile": {"dietary_restrictions": ["vegetarian"]},
        "stream_messages": [],
    }
    unified = (await merge(state, _runtime(_mcp())))["unified_request"]  # type: ignore[arg-type]
    filters = split_restrictions(unified.dietary_restrictions).tag_filters
    assert filters == ["vegetarian"]

    recipe_db = get_recipe_db()
    try:
        everything = await search_recipes(recipe_db, dietary_filters=[], max_results=500)
        filtered = await search_recipes(recipe_db, dietary_filters=filters, max_results=500)
    finally:
        await recipe_db.close()
    assert 0 < filtered.total_matched < everything.total_matched
    assert all("vegetarian" in r.dietary_tags for r in filtered.results)
    assert any("vegetarian" not in r.dietary_tags for r in everything.results)
