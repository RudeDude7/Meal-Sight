"""The first-use journey's backend half: what a recipe page can ask about the pantry before the Cook
button, what a result says about how much the pantry holds, and an explanation that does not print a whole
recipe."""

from __future__ import annotations

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.nodes.reason import _no_cookable_explanation
from mealsight.api.routers.recommend import _serialize_result
from tests.test_api.test_app import FakeManager, running_client


async def test_the_pantry_check_says_what_the_pantry_cannot_supply() -> None:
    manager = FakeManager(
        {
            ("pantry_manager", "get_pantry"): ToolCallResult(
                success=True, data={"items": [{"name": "egg"}, {"name": "butter"}], "count": 2}
            ),
            ("recipe_engine", "match_ingredients"): ToolCallResult(
                success=True,
                data={
                    "can_cook": False,
                    "missing_items": [{"name": "flour", "importance": "critical"}],
                    "assumed_staples": ["salt"],
                },
            ),
        }
    )
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/recipes/r1/pantry-check")

    assert response.status_code == 200
    assert response.json() == {
        "pantry_count": 2,
        "can_cook": False,
        "missing_ingredient_names": ["flour"],
        "assumed_staples": ["salt"],
    }
    match_call = next(args for _s, name, args in manager.calls if name == "match_ingredients")
    assert match_call == {"recipe_id": "r1", "available_ingredients": ["egg", "butter"]}


async def test_an_empty_pantry_is_counted_as_zero_not_as_unknown() -> None:
    manager = FakeManager(
        {
            ("pantry_manager", "get_pantry"): ToolCallResult(success=True, data={"items": [], "count": 0}),
            ("recipe_engine", "match_ingredients"): ToolCallResult(
                success=True, data={"can_cook": False, "missing_items": [{"name": "egg"}]}
            ),
        }
    )
    async with running_client(manager) as (client, _m):
        body = (await client.get("/api/recipes/r1/pantry-check")).json()
    assert body["pantry_count"] == 0 and body["missing_ingredient_names"] == ["egg"]


def _state(**over: object) -> dict[str, object]:
    candidates = [
        {"recipe_id": "a", "can_cook": False, "assumed_staples": ["salt"]},
        {"recipe_id": "b", "can_cook": True, "assumed_staples": ["oil"]},
        {"recipe_id": "c", "can_cook": True, "assumed_staples": []},
    ]
    return {"pantry_items": [{"name": "x"}] * 4, "matched_recipes": candidates, **over}


def test_a_result_says_how_much_the_pantry_holds_and_how_many_candidates_were_cookable() -> None:
    result = _serialize_result(_state(closest_recipe={"recipe_id": "a"}))  # type: ignore[arg-type]
    assert result["pantry_count"] == 4 and result["cookable_count"] == 2


def test_the_staples_named_are_the_chosen_recipes_own() -> None:
    chosen = _serialize_result(_state(top_recommendation={"available": True, "recipe_id": "b"}))  # type: ignore[arg-type]
    closest = _serialize_result(_state(closest_recipe={"recipe_id": "a"}))  # type: ignore[arg-type]
    assert chosen["assumed_staples"] == ["oil"] and closest["assumed_staples"] == ["salt"]


def test_an_empty_pantry_is_a_zero_in_the_result() -> None:
    assert _serialize_result({"pantry_items": [], "matched_recipes": []})["pantry_count"] == 0  # type: ignore[arg-type]


def test_an_explanation_names_a_few_missing_items_and_counts_the_rest() -> None:
    names = [f"item{i}" for i in range(101)]
    closest = [{"name": "Big Stew", "missing_items": [{"name": n} for n in names]}]
    text = _no_cookable_explanation(closest)["explanation"]
    assert "item0, item1, item2, item3, item4, item5 and 95 more" in text
    assert "item50" not in text
    few = _no_cookable_explanation([{"name": "S", "missing_items": [{"name": "a"}, {"name": "b"}]}])
    assert "it needs a, b." in few["explanation"]
