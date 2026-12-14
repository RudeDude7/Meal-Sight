"""Cross-plan variety: the signal, its decay, and what it must not do to a liked dish."""

from __future__ import annotations

from mealsight.planning.models import PlanCandidate
from mealsight.planning.scheduler import build_schedule
from mealsight.planning.variety import Sighting, variety_scores


def test_a_recipe_cooked_yesterday_scores_near_one_and_fades_to_nothing_by_the_window() -> None:
    scores = variety_scores(
        [Sighting("a", "cooked", 1), Sighting("b", "cooked", 14), Sighting("c", "cooked", 28)]
    )
    assert scores["a"].score > 0.9
    assert 0.45 < scores["b"].score < 0.55
    assert "c" not in scores  # the window is over: no weight at all


def test_a_cook_outweighs_a_plan_that_was_only_shown_and_a_recommendation_fades_sooner() -> None:
    scores = variety_scores(
        [
            Sighting("cooked", "cooked", 7),
            Sighting("planned", "planned", 7),
            Sighting("rec", "recommended", 7),
        ]
    )
    assert scores["cooked"].score > scores["planned"].score > scores["rec"].score
    assert variety_scores([Sighting("rec", "recommended", 14)]) == {}  # 14-day window


def test_a_recipe_takes_its_strongest_sighting_and_says_which() -> None:
    seen = variety_scores([Sighting("x", "recommended", 1), Sighting("x", "cooked", 3)])
    assert "cooked this 3 days ago" in seen["x"].note


def test_future_dated_sightings_are_ignored() -> None:
    assert variety_scores([Sighting("x", "planned", -2)]) == {}


def _candidate(recipe_id: str, **overrides: object) -> PlanCandidate:
    base: dict[str, object] = {
        "recipe_id": recipe_id,
        "name": recipe_id,
        "cuisine": recipe_id,
        "meal_type": "main",
        "cook_time_minutes": 30,
        "match_score": 0.8,
        "can_cook": True,
        "critical_missing": [],
        "missing_ingredient_names": [],
        "all_ingredient_names": [],
        "protein_type": None,
        "uses_expiring_ingredient_names": [],
        "cuisine_score": 0.5,
        "repetition_score": 0.0,
        "repetition_recommendation": None,
    }
    return PlanCandidate(**{**base, **overrides})  # type: ignore[arg-type]


def _pick(candidates: list[PlanCandidate]) -> str:
    return build_schedule(candidates, 1, 3, enable_overlap_bonus=False).days[0].recipe_id


def test_a_slightly_better_fit_loses_to_a_fresh_alternative_when_it_was_just_seen() -> None:
    seen = _candidate("seen", match_score=0.85, variety_score=0.96)
    fresh = _candidate("fresh", match_score=0.75)
    assert _pick([seen, fresh]) == "fresh"


def test_a_much_better_fit_still_wins_so_variety_is_a_nudge_not_a_ban() -> None:
    seen = _candidate("seen", match_score=1.0, variety_score=0.96)
    fresh = _candidate("fresh", match_score=0.4)
    assert _pick([seen, fresh]) == "seen"


def test_a_liked_dish_is_not_penalised_for_being_seen_and_gets_its_rating_lift() -> None:
    loved = _candidate("loved", match_score=0.75, variety_score=0.96, rating_adjustment=0.1)
    other = _candidate("other", match_score=0.8)
    assert _pick([loved, other]) == "loved"


def test_a_disliked_dish_loses_by_its_rating_whether_or_not_it_was_seen() -> None:
    disliked = _candidate("disliked", match_score=0.9, rating_adjustment=-0.3)
    other = _candidate("other", match_score=0.6)
    assert _pick([disliked, other]) == "other"


def test_the_seen_note_reaches_the_day_only_when_a_seen_recipe_was_chosen() -> None:
    seen = _candidate("seen", variety_score=0.5, seen_note="You cooked this 3 days ago.")
    unseen = _candidate("unseen", seen_note="stale note without a score")
    schedule = build_schedule([seen], 1, 3, enable_overlap_bonus=False)
    assert schedule.days[0].seen_note == "You cooked this 3 days ago."
    assert build_schedule([unseen], 1, 3, enable_overlap_bonus=False).days[0].seen_note is None
