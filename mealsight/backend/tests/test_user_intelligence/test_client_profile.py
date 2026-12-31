"""The browser-held profile overlay (mealsight.user_intelligence.client_profile): validation, how it combines
with the server profile, and how a stated favourite cuisine seeds a preference score."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mealsight.user_intelligence.client_profile import (
    STATED_CUISINE_DATA_POINTS,
    STATED_CUISINE_STARS,
    ClientProfile,
    apply_client_profile,
)
from mealsight.user_intelligence.models import UserProfile
from mealsight.user_intelligence.scoring import normalize_rating, pool_with_stated_rating

SINGLE_REAL_FIVE_STAR_SCORE = (1.0 * 1 + 3 * 0.5) / (1 + 3)  # 0.625, what one cooked-and-rated meal earns


def _server_profile(**overrides: object) -> UserProfile:
    values: dict[str, object] = {
        "dietary_restrictions": [],
        "disliked_ingredients": [],
        "preferred_cook_time_minutes": 30,
        "household_size": 1,
        "protein_preference": None,
        "cooking_skill": "intermediate",
        "budget_sensitivity": "moderate",
        "cuisine_preferences": {},
        "cuisine_preference_data_points": {},
    }
    values.update(overrides)
    return UserProfile(**values)  # type: ignore[arg-type]


# ---- validation -----------------------------------------------------------------------------------------


def test_fields_nothing_reads_are_rejected() -> None:
    with pytest.raises(ValidationError):
        ClientProfile.model_validate({"cooking_skill": "advanced"})
    with pytest.raises(ValidationError):
        ClientProfile.model_validate({"budget_sensitivity": "budget"})


def test_a_restriction_is_normalized_and_an_unknown_one_is_rejected_not_dropped() -> None:
    assert ClientProfile.model_validate(
        {"dietary_restrictions": ["Veggie", "no nuts"]}
    ).dietary_restrictions == [
        "vegetarian",
        "nut-free",
    ]
    with pytest.raises(ValidationError):
        ClientProfile.model_validate({"dietary_restrictions": ["fruitarian"]})


def test_an_empty_profile_is_empty() -> None:
    assert ClientProfile().is_empty()
    assert not ClientProfile(household_size=2).is_empty()


# ---- combining with the server profile ------------------------------------------------------------------


def test_skipping_onboarding_leaves_the_server_profile_unchanged() -> None:
    base = _server_profile(dietary_restrictions=["vegan"], household_size=3)
    assert apply_client_profile(base, ClientProfile()) == base


def test_lists_are_unioned_and_scalars_override() -> None:
    base = _server_profile(dietary_restrictions=["vegan"], disliked_ingredients=["olives"], household_size=1)
    merged = apply_client_profile(
        base,
        ClientProfile(
            dietary_restrictions=["gluten-free"],
            disliked_ingredients=["Olives", "cilantro"],
            household_size=4,
            preferred_cook_time_minutes=20,
            protein_preference="chicken",
        ),
    )
    assert merged.dietary_restrictions == ["vegan", "gluten-free"]  # a server restriction is never dropped
    assert merged.disliked_ingredients == ["olives", "cilantro"]  # no duplicate, case-insensitively
    assert (merged.household_size, merged.preferred_cook_time_minutes) == (4, 20)
    assert merged.protein_preference == "chicken"


def test_the_overlay_works_when_the_server_profile_could_not_be_fetched() -> None:
    merged = apply_client_profile(None, ClientProfile(dietary_restrictions=["vegetarian"]))
    assert merged.dietary_restrictions == ["vegetarian"]
    assert merged.preferred_cook_time_minutes == 30  # the same defaults the server uses


# ---- seeding cuisine scores -----------------------------------------------------------------------------


def test_a_stated_cuisine_seeds_a_weak_score_with_the_documented_data_points() -> None:
    merged = apply_client_profile(_server_profile(), ClientProfile(favourite_cuisines=["Indian"]))
    # "Indian" resolves through the cuisine families to the corpus label "India".
    assert list(merged.cuisine_preferences) == ["India"]
    assert merged.cuisine_preference_data_points == {"India": STATED_CUISINE_DATA_POINTS} == {"India": 1}
    expected = (normalize_rating(STATED_CUISINE_STARS) * 1 + 3 * 0.5) / (1 + 3)
    assert merged.cuisine_preferences["India"] == pytest.approx(expected)
    assert merged.cuisine_preferences["India"] == pytest.approx(0.5625)


def test_a_stated_preference_is_weaker_than_one_rated_meal_but_above_neutral() -> None:
    score = apply_client_profile(
        _server_profile(), ClientProfile(favourite_cuisines=["Italian"])
    ).cuisine_preferences["Italian"]
    assert 0.5 < score < SINGLE_REAL_FIVE_STAR_SCORE


def test_real_ratings_outweigh_a_stated_preference() -> None:
    # Two real 5-star meals shrink to (2 + 1.5) / 5 = 0.7: the server score is what the scoring layer wrote.
    server_score = (1.0 * 2 + 3 * 0.5) / (2 + 3)
    base = _server_profile(
        cuisine_preferences={"Italian": server_score}, cuisine_preference_data_points={"Italian": 2}
    )
    merged = apply_client_profile(base, ClientProfile(favourite_cuisines=["italian"]))
    assert merged.cuisine_preference_data_points == {"Italian": 3}  # 2 real + 1 stated
    # pooled raw mean = (2.0 + 0.75) / 3, shrunk over 3 points
    assert merged.cuisine_preferences["Italian"] == pytest.approx(((2.0 + 0.75) + 1.5) / 6)
    assert merged.cuisine_preferences["Italian"] > server_score - 0.05  # still well above neutral


def test_pooling_with_no_evidence_is_the_stated_value_shrunk() -> None:
    assert pool_with_stated_rating(None, 0, 0.75, 1) == (pytest.approx(0.5625), 1)


@pytest.mark.parametrize("field", ["disliked_ingredients", "favourite_cuisines"])
def test_an_over_long_list_entry_is_refused_with_a_sentence_not_cut(field: str) -> None:
    long_item = "x" * 61
    with pytest.raises(ValidationError) as caught:
        ClientProfile.model_validate({field: [long_item]})
    assert "Keep each entry to 60 characters or fewer" in str(caught.value)
    assert ClientProfile.model_validate({field: ["y" * 60]}).model_dump()[field] == [
        "y" * 60
    ]  # at the limit: kept whole


def test_the_length_is_counted_after_extra_spaces_are_collapsed() -> None:
    padded = "  ".join(["word"] * 12)  # 12*4 + 11*2 = 70 raw characters, 59 once single-spaced
    assert ClientProfile.model_validate({"disliked_ingredients": [padded]}).disliked_ingredients == [
        " ".join(["word"] * 12)
    ]


def test_an_over_long_protein_preference_is_refused_too() -> None:
    with pytest.raises(ValidationError):
        ClientProfile.model_validate({"protein_preference": "p" * 61})
