"""Per-recipe rating feedback in ranking, in the reasoning guard and in the Taste row."""

from __future__ import annotations

import importlib
from typing import Any

import pytest

from mealsight.agent.nodes.match_rank import (
    CRITICAL_MISSING_PENALTY,
    RECIPE_DISLIKE_WEIGHT,
    RECIPE_GUARD_ADJUSTMENT,
    RECIPE_LIKE_WEIGHT,
    REPETITION_PENALTY_WEIGHT,
    match_rank,
    recipe_rating_adjustment,
)
from mealsight.agent.nodes.reason import reason
from mealsight.agent.reasoning_facts import rating_stars, taste_dimension
from mealsight.agent.state import MealSightState
from tests.test_agent.test_nodes import (
    FakeMCP,
    FakeProvider,
    RecipeAwareMCP,
    _candidate,
    _decision,
    _fake_runtime,
    _match_data,
    _recipe,
    _repetition_data,
    _runtime,
    _unified,
    reason_module,
)

match_rank_module = importlib.import_module("mealsight.agent.nodes.match_rank")

ONE_STAR = 0.375  # a single 1-star rating after the cuisine-style shrinkage
THREE_ONE_STARS = 0.25
FIVE_STAR = 0.625


def _mcp(**scores: float) -> RecipeAwareMCP:
    return RecipeAwareMCP(
        match_ingredients={rid: _match_data(score) for rid, score in scores.items()},
        check_repetition={rid: _repetition_data() for rid in scores},
        nutrition={rid: {"totals": {}} for rid in scores},
    )


def _rank_state(ids: list[str], ratings: dict[str, float] | None = None, **extra: Any) -> MealSightState:
    profile: dict[str, Any] = {}
    if ratings:
        profile = {
            "recipe_ratings": ratings,
            "recipe_rating_data_points": dict.fromkeys(ratings, 1),
        }
    state: MealSightState = {
        "recipe_candidates": [_recipe(rid) for rid in ids],
        "unified_request": _unified(**extra),
        "user_profile": profile,
        "stream_messages": [],
    }
    return state


def _ids(result: dict[str, Any]) -> list[str]:
    return [r["recipe_id"] for r in result["matched_recipes"]]


# --- the adjustment itself ---------------------------------------------------------------------------


def test_the_adjustment_is_asymmetric_and_capped() -> None:
    assert recipe_rating_adjustment(None) == 0.0
    assert recipe_rating_adjustment(0.5) == 0.0
    assert recipe_rating_adjustment(ONE_STAR) == pytest.approx(-0.10)
    assert recipe_rating_adjustment(THREE_ONE_STARS) == pytest.approx(-0.20)
    assert recipe_rating_adjustment(0.0) == pytest.approx(-RECIPE_DISLIKE_WEIGHT)
    assert recipe_rating_adjustment(FIVE_STAR) == pytest.approx(RECIPE_LIKE_WEIGHT)
    assert recipe_rating_adjustment(1.0) == pytest.approx(RECIPE_LIKE_WEIGHT), "boosts never exceed the cap"
    assert RECIPE_DISLIKE_WEIGHT == 0.40 and RECIPE_LIKE_WEIGHT == 0.10


def test_a_single_one_star_reaches_the_guard_and_a_two_star_does_not() -> None:
    assert recipe_rating_adjustment(ONE_STAR) <= RECIPE_GUARD_ADJUSTMENT
    two_star = (0.25 + 1.5) / 4  # one 2-star rating
    assert recipe_rating_adjustment(two_star) > RECIPE_GUARD_ADJUSTMENT


def test_neither_direction_can_rival_the_critical_missing_penalty_or_beat_an_exact_repeat() -> None:
    assert RECIPE_DISLIKE_WEIGHT < CRITICAL_MISSING_PENALTY
    # A loved dish cooked this week still cannot outweigh its own repetition penalty.
    assert RECIPE_LIKE_WEIGHT <= REPETITION_PENALTY_WEIGHT * 1.0


def test_stars_are_recovered_exactly_from_the_shrunk_score() -> None:
    assert rating_stars({"score": ONE_STAR, "data_points": 1}) == "1"
    assert rating_stars({"score": FIVE_STAR, "data_points": 1}) == "5"
    assert rating_stars({"score": THREE_ONE_STARS, "data_points": 3}) == "1"
    assert rating_stars({"score": (0.75 + 1.5) / 4, "data_points": 1}) == "4"
    assert rating_stars(None) is None


# --- ranking ----------------------------------------------------------------------------------------


async def test_a_one_star_recipe_is_demoted_below_a_near_equal_and_unrated_recipes_are_unchanged() -> None:
    scores = {"chak": 0.91, "lentils": 0.89, "pancakes": 0.86}
    before = await match_rank(_rank_state(list(scores)), _fake_runtime(_mcp(**scores)))
    after = await match_rank(_rank_state(list(scores), {"chak": ONE_STAR}), _fake_runtime(_mcp(**scores)))
    assert _ids(before) == ["chak", "lentils", "pancakes"]
    assert _ids(after) == ["lentils", "pancakes", "chak"] or _ids(after)[0] == "lentils"
    by_id = {r["recipe_id"]: r for r in after["matched_recipes"]}
    assert by_id["chak"]["rating_adjustment"] == pytest.approx(-0.10)
    assert by_id["lentils"]["rating_adjustment"] == 0.0 and by_id["lentils"]["recipe_rating"] is None
    old = {r["recipe_id"]: r["composite_score"] for r in before["matched_recipes"]}
    assert by_id["chak"]["composite_score"] == pytest.approx(old["chak"] - 0.10)
    assert by_id["lentils"]["composite_score"] == pytest.approx(old["lentils"])
    assert any("past ratings adjusted" in m for m in after["stream_messages"])


async def test_one_one_star_penalises_it_does_not_ban_a_clearly_better_recipe() -> None:
    scores = {"great": 1.0, "weak": 0.5}
    result = await match_rank(_rank_state(list(scores), {"great": ONE_STAR}), _fake_runtime(_mcp(**scores)))
    assert _ids(result)[0] == "great", (
        "a 1.0 match is only 0.10 down, still ahead of a 0.5 match (0.30 behind)"
    )


async def test_a_loved_recipe_gets_a_small_boost_only() -> None:
    scores = {"a": 0.5, "b": 0.5}
    result = await match_rank(_rank_state(list(scores), {"b": FIVE_STAR}), _fake_runtime(_mcp(**scores)))
    by_id = {r["recipe_id"]: r for r in result["matched_recipes"]}
    assert _ids(result)[0] == "b"
    assert by_id["b"]["composite_score"] - by_id["a"]["composite_score"] == pytest.approx(0.10)


async def test_a_rating_penalty_stacks_with_the_repetition_penalty() -> None:
    def build(rep: float) -> RecipeAwareMCP:
        return RecipeAwareMCP(
            match_ingredients={"r": _match_data(0.8)},
            check_repetition={"r": _repetition_data(rep)},
            nutrition={"r": {"totals": {}}},
        )

    plain = await match_rank(_rank_state(["r"]), _fake_runtime(build(0.0)))
    repeat = await match_rank(_rank_state(["r"]), _fake_runtime(build(1.0)))
    both = await match_rank(_rank_state(["r"], {"r": ONE_STAR}), _fake_runtime(build(1.0)))
    base = plain["matched_recipes"][0]["composite_score"]
    assert repeat["matched_recipes"][0]["composite_score"] == pytest.approx(base - 0.10)
    assert both["matched_recipes"][0]["composite_score"] == pytest.approx(base - 0.10 - 0.10)


async def test_a_rating_never_overrides_a_hard_constraint() -> None:
    mcp = RecipeAwareMCP(
        match_ingredients={
            "nutty": _match_data(0.95, matched_items=[{"name": "almonds"}]),
            "clean": _match_data(0.4, matched_items=[{"name": "rice"}]),
        },
        check_repetition={"nutty": _repetition_data(), "clean": _repetition_data()},
        nutrition={"nutty": {"totals": {}}, "clean": {"totals": {}}},
    )
    # The user loved the nutty one (5 stars), and now asks to avoid nuts: the constraint wins.
    state = _rank_state(["nutty", "clean"], {"nutty": FIVE_STAR}, avoid_ingredients=["nut"])
    result = await match_rank(state, _fake_runtime(mcp))
    assert _ids(result) == ["clean"]


async def test_a_penalised_recipe_still_ranks_first_among_cookable_when_nothing_else_is_cookable() -> None:
    mcp = RecipeAwareMCP(
        match_ingredients={
            "disliked": _match_data(0.9),
            "other": _match_data(0.3, can_cook=False),
        },
        check_repetition={"disliked": _repetition_data(), "other": _repetition_data()},
        nutrition={"disliked": {"totals": {}}, "other": {"totals": {}}},
    )
    result = await match_rank(_rank_state(["disliked", "other"], {"disliked": 0.0}), _fake_runtime(mcp))
    cookable = [r["recipe_id"] for r in result["matched_recipes"] if r["can_cook"]]
    assert cookable == ["disliked"], "still ranked, still cookable: nothing removed it"


async def test_a_penalised_cookable_recipe_is_kept_in_the_window_the_reasoning_step_sees() -> None:
    # Six uncookable recipes, each above the heavily penalised (five 1-star) cookable one on composite.
    ids = [f"u{i}" for i in range(6)]
    mcp = RecipeAwareMCP(
        match_ingredients={
            **{rid: _match_data(0.45, can_cook=False) for rid in ids},
            "only_cookable": _match_data(0.5),
        },
        check_repetition={rid: _repetition_data() for rid in [*ids, "only_cookable"]},
        nutrition={rid: {"totals": {}} for rid in [*ids, "only_cookable"]},
    )
    state = _rank_state([*ids, "only_cookable"], {"only_cookable": 0.0})
    result = await match_rank(state, _fake_runtime(mcp))
    window = [r["recipe_id"] for r in result["matched_recipes"][: match_rank_module.NUTRITION_TOP_K]]
    assert "only_cookable" in window
    top = [r for r in result["matched_recipes"] if r["recipe_id"] == "only_cookable"][0]
    assert top["rating_adjustment"] == pytest.approx(-0.40)
    others = [r["composite_score"] for r in result["matched_recipes"] if r["recipe_id"] != "only_cookable"]
    assert top["composite_score"] < min(others), "it really did rank below every uncookable recipe"


def test_the_ranking_weights_that_changed_are_visible_to_the_provenance_hash() -> None:
    names = {n for n in dir(match_rank_module) if n.endswith(("_WEIGHT", "_PENALTY"))}
    assert {"RECIPE_DISLIKE_WEIGHT", "RECIPE_LIKE_WEIGHT"} <= names


# --- the guard in the reasoning step ------------------------------------------------------------------


def _rated(recipe_id: str, name: str, adjustment: float, composite: float, **extra: Any) -> dict[str, Any]:
    score = ONE_STAR if adjustment < 0 else None
    return _candidate(
        recipe_id=recipe_id,
        name=name,
        composite_score=composite,
        rating_adjustment=adjustment,
        recipe_rating={"score": score, "data_points": 1} if score is not None else None,
        **extra,
    )


async def test_the_model_cannot_choose_a_one_star_recipe_over_an_unrated_cookable_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reason_module, "get_text_provider", lambda: FakeProvider(_decision("chak")))
    state: MealSightState = {
        "unified_request": _unified(),
        "matched_recipes": [
            _rated("chak", "Chakchouka", -0.10, 0.70),
            _rated("lentils", "French Lentils", 0.0, 0.69),
        ],
        "stream_messages": [],
    }
    top = (await reason(state, _runtime(FakeMCP())))["top_recommendation"]
    assert top["recipe_id"] == "lentils"
    assert top["overrode_disliked_choice"] is True and top["model_chosen_recipe_id"] == "chak"
    assert "rated Chakchouka 1/5" in top["overall_summary"]
    assert top["reasoning"]["chosen_recipe_id"] == "lentils"


async def test_a_disliked_recipe_is_still_chosen_when_nothing_else_is_cookable_and_the_taste_row_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(reason_module, "get_text_provider", lambda: FakeProvider(_decision("chak")))
    state: MealSightState = {
        "unified_request": _unified(),
        "matched_recipes": [
            _rated("chak", "Chakchouka", -0.10, 0.70),
            _candidate(recipe_id="far", name="Far Away", can_cook=False, composite_score=0.2),
        ],
        "user_profile": {"cuisine_preferences": {}},
        "stream_messages": [],
    }
    top = (await reason(state, _runtime(FakeMCP())))["top_recommendation"]
    assert top["recipe_id"] == "chak" and not top.get("overrode_disliked_choice")
    taste = top["reasoning"]["taste_reasoning"]
    assert taste["applies"] is True
    assert taste["reasoning"].startswith("You rated this recipe 1/5.")
    assert (
        "no other recipe among the 2 considered can be cooked right now, so it is still recommended"
        in (taste["reasoning"])
    )


async def test_a_two_star_recipe_is_not_guarded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reason_module, "get_text_provider", lambda: FakeProvider(_decision("meh")))
    state: MealSightState = {
        "unified_request": _unified(),
        "matched_recipes": [
            _rated("meh", "Meh", -0.05, 0.70),
            _rated("fine", "Fine", 0.0, 0.69),
        ],
        "stream_messages": [],
    }
    top = (await reason(state, _runtime(FakeMCP())))["top_recommendation"]
    assert top["recipe_id"] == "meh"


def test_the_taste_row_says_what_a_rating_did_in_each_situation() -> None:
    info = {"score": ONE_STAR, "data_points": 1}
    me = {"recipe_id": "a", "recipe_rating": info, "rating_adjustment": -0.10, "composite_score": 0.5}
    better = {"recipe_id": "b", "name": "Better", "can_cook": True, "composite_score": 0.6}
    worse = {"recipe_id": "c", "name": "Worse", "can_cook": True, "composite_score": 0.4}
    assert "Better ranked higher" in taste_dimension(me, {}, [me, better])["reasoning"]
    assert (
        "nothing else that can be cooked ranked higher even so"
        in (taste_dimension(me, {}, [me, worse])["reasoning"])
    )
    loved = {**me, "recipe_rating": {"score": FIVE_STAR, "data_points": 1}, "rating_adjustment": 0.10}
    assert "That raised its ranking." in taste_dimension(loved, {}, [loved])["reasoning"]
    assert taste_dimension({"recipe_id": "z"}, {}, [])["applies"] is False
