"""The "what if I had these" explorer: deterministic re-matching against a hypothetical pantry."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from mealsight.agent.explore_context import build_explore_context
from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.matching.explore import ExploreContext, explore
from mealsight.matching.substitutions import reset_substitution_cache
from mealsight.matching.synonyms import reset_synonym_cache
from tests.test_agent.test_nodes import _unified
from tests.test_recipe_engine.conftest import insert_recipe


@pytest.fixture(autouse=True)
def _reset_caches() -> None:
    reset_synonym_cache()
    reset_substitution_cache()


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "recipes_test.db", name="recipes", schema_path=SCHEMA_DIR / "recipes.sql")
    await init_database(database, database.schema_path)
    yield database
    await database.close()


def line(name: str, importance: str = "critical") -> dict[str, Any]:
    return {"name": name, "quantity": 1, "unit": "", "importance": importance}


async def seed(db: Database) -> None:
    # Cookies: pantry has peanut butter and flour; eggs AND sugar are both critical and missing.
    await insert_recipe(
        db,
        recipe_id="cookies",
        name="Peanut Butter Cookies",
        ingredients=[line("peanut butter"), line("flour", "important"), line("egg"), line("sugar")],
        dietary_tags=["vegetarian"],
    )
    # Omelette needs eggs and cheese (cheese missing too), so eggs alone do not open it either.
    await insert_recipe(
        db,
        recipe_id="omelette",
        name="Cheese Omelette",
        ingredients=[line("egg"), line("cheese"), line("butter")],
        dietary_tags=["vegetarian"],
    )
    # Not vegetarian: chicken is a critical missing ingredient.
    await insert_recipe(
        db,
        recipe_id="chicken",
        name="Chicken Soup",
        ingredients=[line("chicken"), line("onion"), line("carrot")],
        dietary_tags=[],
    )


def context(**overrides: Any) -> ExploreContext:
    base: dict[str, Any] = {
        "recipe_ids": ["cookies", "omelette", "chicken"],
        "pantry_names": ["peanut butter", "flour", "butter", "onion", "carrot"],
    }
    return ExploreContext(**{**base, **overrides})


async def test_ticking_one_ingredient_opens_nothing_and_two_open_the_recipe(db: Database) -> None:
    await seed(db)
    ctx = context()

    none = await explore(db, ctx, [])
    assert none.cookable == [] and none.cookable_before == 0

    one = await explore(db, ctx, ["eggs"])
    assert one.ticked == ["egg"], "ticks are canonicalised the way pantry names are"
    assert one.cookable == [], "eggs alone leave sugar (critical) missing"

    two = await explore(db, ctx, ["eggs", "sugar"])
    assert [r.name for r in two.cookable] == ["Peanut Butter Cookies"]
    assert two.cookable[0].newly_cookable and two.cookable[0].still_missing == []
    assert two.cookable_before == 0


async def test_missing_ingredients_are_ranked_by_what_they_unlock_and_unlocking_nothing_is_stated(
    db: Database,
) -> None:
    await seed(db)
    # Chicken alone WOULD open the soup (the pantry has the rest), so it ranks first when allowed...
    open_pool = await explore(db, context(), [])
    assert open_pool.ingredients[0].name == "chicken" and open_pool.ingredients[0].unlocks_alone == 1
    # ...and for a vegetarian nothing unlocks on its own, but egg is needed by two recipes and stays visible.
    first = await explore(db, context(dietary_restrictions=["vegetarian"]), [])
    by_name = {i.name: i for i in first.ingredients}
    assert all(i.unlocks_alone == 0 for i in first.ingredients)
    assert by_name["egg"].needed_by == 2
    assert first.ingredients[0].name == "egg"

    # With sugar ticked, egg alone now opens the cookies: it unlocks one and is ranked first with a reason.
    after = await explore(db, context(dietary_restrictions=["vegetarian"]), ["sugar"])
    egg = next(i for i in after.ingredients if i.name == "egg")
    assert egg.unlocks_alone == 1 and egg.unlocks == ["Peanut Butter Cookies"]
    assert after.ingredients[0].name == "egg"


async def test_closest_recipes_say_what_is_still_missing_when_nothing_opens(db: Database) -> None:
    await seed(db)
    result = await explore(db, context(), ["eggs"])
    cookies = next(r for r in result.closest if r.name == "Peanut Butter Cookies")
    assert cookies.still_missing == ["sugar"]


async def test_a_vegetarian_is_never_offered_the_ingredients_of_a_non_vegetarian_recipe(db: Database) -> None:
    await seed(db)
    ctx = context(dietary_restrictions=["vegetarian"])
    result = await explore(db, ctx, [])
    # The chicken recipe IS in the shortlist; it is excluded here, with the reason.
    assert [e.name for e in result.excluded] == ["Chicken Soup"]
    assert "vegetarian" in result.excluded[0].reason
    assert "chicken" not in {i.name for i in result.ingredients}
    assert result.considered == 2 and result.pool_size == 3
    # Without the restriction the same shortlist DOES offer chicken: the exclusion is what removed it.
    open_pool = await explore(db, context(), [])
    assert "chicken" in {i.name for i in open_pool.ingredients}


async def test_a_ticked_ingredient_that_breaks_a_restriction_is_dropped_with_a_visible_reason(
    db: Database,
) -> None:
    await seed(db)
    ctx = context(dietary_restrictions=["vegetarian"])
    result = await explore(db, ctx, ["chicken", "eggs", "bacon"])
    assert result.ticked == ["egg"]
    dropped = {d.name: d.reason for d in result.dropped_ticks}
    assert dropped == {"chicken": "it is not vegetarian", "bacon": "it is not vegetarian"}


async def test_ingredient_enforced_and_avoided_ingredients_are_dropped_too(db: Database) -> None:
    await seed(db)
    peanut = await explore(db, context(dietary_restrictions=["peanut-free"]), ["peanut butter", "sugar"])
    assert [d.name for d in peanut.dropped_ticks] == ["peanut butter"]
    assert "peanut" in peanut.dropped_ticks[0].reason
    assert "Peanut Butter Cookies" in [e.name for e in peanut.excluded]

    avoided = await explore(db, context(avoid_terms=["egg"]), ["eggs", "sugar"])
    assert [d.reason for d in avoided.dropped_ticks] == ["you asked to avoid egg"]
    assert {e.name for e in avoided.excluded} == {"Peanut Butter Cookies", "Cheese Omelette"}


async def test_a_vegan_cannot_tick_dairy_or_egg(db: Database) -> None:
    await seed(db)
    result = await explore(db, context(dietary_restrictions=["vegan"]), ["cheese", "eggs", "rice"])
    assert {d.name for d in result.dropped_ticks} == {"cheese", "egg"}
    assert result.ticked == ["rice"]


async def test_an_ambiguous_ingredient_is_left_out_with_an_honest_reason_not_called_non_vegan(
    db: Database,
) -> None:
    """Found 2026-12-27: naan and wine cannot be verified vegan, but they are not known to break it."""
    await seed(db)
    result = await explore(db, context(dietary_restrictions=["vegan"]), ["cheese", "naan", "white wine"])

    reasons = {d.name: d.reason for d in result.dropped_ticks}
    assert reasons["cheese"] == "it is not vegan"
    assert reasons["naan"] == "it is often made with something that is not vegan"
    assert reasons["white wine"] == reasons["naan"]
    assert "(" not in reasons["naan"] and "verifiable" not in reasons["naan"]  # no lexicon text for the user


async def test_restrictions_the_system_cannot_check_are_returned_not_hidden(db: Database) -> None:
    await seed(db)
    result = await explore(db, context(dietary_restrictions=["low-sodium"]), [])
    assert result.unenforced_restrictions == ["low-sodium"]


async def test_ticking_everything_at_once_opens_every_eligible_recipe_and_ranks_nothing_left(
    db: Database,
) -> None:
    await seed(db)
    first = await explore(db, context(), [])
    everything = [i.name for i in first.ingredients]
    result = await explore(db, context(), everything)
    assert {r.name for r in result.cookable} == {"Peanut Butter Cookies", "Cheese Omelette", "Chicken Soup"}
    assert result.ingredients == [] and result.closest == []
    assert result.elapsed_ms < 1000


async def test_blank_and_repeated_ticks_are_handled_and_nothing_is_written(db: Database) -> None:
    await seed(db)
    ctx = context()
    result = await explore(db, ctx, ["!!!", "egg", "eggs", "EGG"])
    assert result.ticked == ["egg"]
    assert [d.name for d in result.dropped_ticks] == ["!!!"]
    assert ctx.pantry_names == ["peanut butter", "flour", "butter", "onion", "carrot"], (
        "the context is frozen"
    )


async def test_an_expired_or_unknown_recipe_id_is_skipped_not_an_error(db: Database) -> None:
    await seed(db)
    result = await explore(db, context(recipe_ids=["cookies", "no-such-recipe"]), [])
    assert result.pool_size == 2 and result.considered == 1


def test_the_context_is_built_only_for_a_run_that_found_nothing_cookable() -> None:
    state: Any = {
        "recipe_candidates": [{"recipe_id": "a"}, {"id": "b"}],
        "top_recommendation": {"available": False},
        "pantry_items": [
            {"name": "egg", "category": "protein", "estimated_shelf_days": 20, "days_remaining": 10}
        ],
        "user_profile": {"disliked_ingredients": ["olives"]},
    }
    built = build_explore_context(state)
    assert built is not None
    assert built["recipe_ids"] == ["a", "b"] and built["disliked_terms"] == ["olives"]
    assert build_explore_context({**state, "top_recommendation": {"available": True}}) is None
    assert build_explore_context({**state, "recipe_candidates": []}) is None


async def test_cards_say_whether_there_is_enough_of_what_the_pantry_has_without_changing_cookability(
    db: Database,
) -> None:
    await insert_recipe(
        db,
        recipe_id="frittata",
        name="Frittata",
        ingredients=[
            {"name": "egg", "quantity": 6, "unit": "", "importance": "critical"},
            {"name": "onion", "quantity": 1, "unit": "", "importance": "important"},
        ],
        dietary_tags=["vegetarian"],
    )
    stock = [
        {"name": "egg", "quantity": 2, "unit": None},
        {"name": "onion", "quantity": 1, "unit": "container"},
    ]
    base = {"recipe_ids": ["frittata"], "pantry_names": ["egg", "onion"]}

    plain = await explore(db, ExploreContext(**base), [])
    shown = await explore(db, ExploreContext(**base, pantry_rows=stock, servings=4), [])

    assert [c.can_cook for c in plain.cookable] == [c.can_cook for c in shown.cookable] == [True]  # unchanged
    assert plain.cookable[0].sufficiency is None  # no rows given, no claim
    card = shown.cookable[0].sufficiency
    assert card is not None
    assert [s.note for s in card.short] == ["egg: have 2 of 6"]
    assert (card.checked_count, card.not_checked_count) == (1, 1)  # onion is a container with no amount


async def test_a_ticked_ingredient_is_hypothetical_so_it_is_never_checked_against_the_pantry(
    db: Database,
) -> None:
    await insert_recipe(
        db,
        recipe_id="frittata",
        name="Frittata",
        ingredients=[
            {"name": "egg", "quantity": 6, "unit": "", "importance": "critical"},
            {"name": "onion", "quantity": 1, "unit": "", "importance": "important"},
        ],
        dietary_tags=["vegetarian"],
    )

    result = await explore(
        db,
        ExploreContext(
            recipe_ids=["frittata"], pantry_names=["onion"], pantry_rows=[{"name": "onion", "quantity": 3}]
        ),  # type: ignore[list-item]
        ["egg"],
    )

    card = result.cookable[0].sufficiency
    assert card is not None
    assert card.short == [] and card.checked_count == 1  # onion only: the ticked egg has no pantry row


def test_the_context_builder_carries_the_pantry_rows_and_servings() -> None:
    state: dict[str, Any] = {
        "top_recommendation": {"available": False},
        "recipe_candidates": [{"recipe_id": "r1"}],
        "pantry_items": [{"name": "egg", "quantity": 1, "unit": None, "package_amount": None}],
        "unified_request": _unified(servings=3),
    }

    context = build_explore_context(state)  # type: ignore[arg-type]

    assert context is not None
    assert context["servings"] == 3
    assert context["pantry_rows"][0]["name"] == "egg"


# ---- a dislike is weaker than an avoid-list entry ---------------------------------------------------------


async def test_the_only_shortlisted_recipe_is_kept_when_it_contains_a_dislike(db: Database) -> None:
    """The recommendation keeps a disliked recipe rather than recommending nothing; the explorer must not
    empty its own search of the one recipe the result is showing (it once said "Searches the 0 recipes")."""
    await seed(db)

    result = await explore(db, context(recipe_ids=["cookies"], disliked_terms=["egg"]), [])

    assert (result.pool_size, result.considered) == (1, 1)
    assert result.excluded == []
    assert [(r.name, r.reason) for r in result.kept_despite_dislike] == [
        ("Peanut Butter Cookies", "contains egg, which you dislike")
    ]
    assert [i.name for i in result.ingredients] == ["egg", "sugar"]  # and its missing ingredients are offered


async def test_a_disliked_recipe_is_left_out_while_another_on_the_shortlist_is_free_of_it(
    db: Database,
) -> None:
    await seed(db)

    result = await explore(db, context(recipe_ids=["cookies", "omelette"], disliked_terms=["sugar"]), [])

    assert (result.pool_size, result.considered) == (2, 1)
    assert [(e.name, e.reason) for e in result.excluded] == [
        ("Peanut Butter Cookies", "contains sugar, which you dislike")
    ]
    assert result.kept_despite_dislike == []


async def test_an_avoid_list_entry_stays_a_hard_exclusion_even_when_it_empties_the_shortlist(
    db: Database,
) -> None:
    await seed(db)

    result = await explore(db, context(recipe_ids=["cookies"], avoid_terms=["egg"]), [])

    assert (result.pool_size, result.considered) == (1, 0)
    assert [e.name for e in result.excluded] == [
        "Peanut Butter Cookies"
    ] and result.kept_despite_dislike == []
