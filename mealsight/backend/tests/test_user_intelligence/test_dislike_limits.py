"""The profile's dislikes: pasted text is cleaned, an entry has a length, and the list has a limit.

A list longer than the matching context holds (100) used to be stored and then broke any plan that needed that
context with a generic 500. It is now refused where it is written, with a sentence."""

from __future__ import annotations

import pytest

from mealsight.db.connection import Database
from mealsight.user_intelligence.preferences import update_preferences

RLO, NUL = "\u202e", "\x00"
_S: dict[str, str] = {}


async def test_a_pasted_dislike_is_cleaned_before_it_is_stored(user_db: Database) -> None:
    profile = await update_preferences(
        "disliked_ingredients", f"{RLO}cilantro{NUL}", user_db=user_db, synonym_map=_S
    )

    assert profile.disliked_ingredients == ["cilantro"]


async def test_a_dislike_longer_than_an_ingredient_name_is_refused_with_a_sentence(user_db: Database) -> None:
    with pytest.raises(ValueError, match="Keep each entry under 60 characters"):
        await update_preferences("disliked_ingredients", "z" * 61, user_db=user_db, synonym_map=_S)


async def test_the_101st_dislike_is_refused_and_a_repeat_of_a_stored_one_is_not(user_db: Database) -> None:
    for start in range(0, 100, 25):
        await update_preferences(
            "disliked_ingredients",
            [f"dislike {n}" for n in range(start, start + 25)],
            user_db=user_db,
            synonym_map=_S,
        )

    with pytest.raises(ValueError, match="up to 100 disliked ingredients. Remove one to add another."):
        await update_preferences("disliked_ingredients", "one more", user_db=user_db, synonym_map=_S)
    again = await update_preferences("disliked_ingredients", "dislike 7", user_db=user_db, synonym_map=_S)
    assert len(again.disliked_ingredients) == 100


def test_the_limit_on_dislikes_is_the_one_the_matching_context_holds() -> None:
    from mealsight.matching.explore import MAX_TERMS
    from mealsight.user_intelligence.models import MAX_DISLIKED_INGREDIENTS

    assert MAX_DISLIKED_INGREDIENTS <= MAX_TERMS
