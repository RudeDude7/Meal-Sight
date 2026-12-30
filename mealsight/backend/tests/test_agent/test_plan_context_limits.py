"""A plan that needs shopping builds an ExploreContext from the profile and the request.

With more than the context holds (100) disliked or avoided terms that used to fail validation inside the
endpoint: a generic 500 for a person who had only kept adding dislikes. The lists are now cut to what the
context holds (logged); the plan itself was matched against every term already."""

from __future__ import annotations

from datetime import date

from mealsight.agent.explore_context import build_explore_context
from mealsight.agent.meal_planner import generate_meal_plan
from mealsight.matching.explore import MAX_TERMS, ExploreContext, fit_terms
from tests.test_agent.test_meal_planner import FakeManager, _standard_manager


def test_fit_terms_keeps_what_fits_and_cuts_the_rest() -> None:
    assert fit_terms(["a", "b"], "x") == ["a", "b"]
    assert fit_terms([f"t{i}" for i in range(MAX_TERMS)], "x") == [f"t{i}" for i in range(MAX_TERMS)]
    assert fit_terms([f"t{i}" for i in range(150)], "x") == [f"t{i}" for i in range(MAX_TERMS)]


def _manager() -> FakeManager:
    return _standard_manager(
        [(f"r{i}", f"cuisine{i}") for i in range(4)], missing={f"r{i}": ["saffron"] for i in range(4)}
    )


async def test_a_plan_with_150_dislikes_still_gives_a_context_the_endpoint_can_build() -> None:
    result = await generate_meal_plan(
        days=3,
        servings=2,
        disliked_ingredients=[f"dislike {i}" for i in range(150)],
        avoid_ingredients=[f"avoid {i}" for i in range(120)],
        today=date(2026, 12, 14),
        manager=_manager(),  # type: ignore[arg-type]
    )

    context = result["readiness_context"]
    assert len(context["disliked_terms"]) == MAX_TERMS and len(context["avoid_terms"]) == MAX_TERMS
    ExploreContext(**context)  # what the endpoint does next: it must not raise


def test_a_recommendation_result_with_150_dislikes_builds_its_explore_block() -> None:
    from tests.test_agent.test_nodes import _unified

    state = {
        "search_exhausted": True,
        "recipe_candidates": [{"recipe_id": "r1"}],
        "unified_request": _unified(),
        "user_profile": {"disliked_ingredients": [f"dislike {i}" for i in range(150)]},
        "pantry_items": [],
    }

    block = build_explore_context(state)  # type: ignore[arg-type]

    assert block is not None and len(block["disliked_terms"]) == MAX_TERMS
