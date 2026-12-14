"""The fewest things to buy: the explorer's own ranking, applied until nothing is left to open."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.matching.explore import ExploreContext
from mealsight.matching.substitutions import reset_substitution_cache
from mealsight.matching.synonyms import reset_synonym_cache
from mealsight.matching.unlock import minimal_unlock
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


async def test_buying_the_shared_ingredient_first_serves_both_recipes(db: Database) -> None:
    await insert_recipe(db, recipe_id="a", name="Egg Fry", ingredients=[line("egg"), line("butter")])
    await insert_recipe(db, recipe_id="b", name="Egg Bake", ingredients=[line("egg"), line("flour")])
    ctx = ExploreContext(recipe_ids=["a", "b"], pantry_names=["butter", "flour"])

    unlock = await minimal_unlock(db, ctx)

    assert [s.name for s in unlock.steps] == ["egg"]  # one purchase, not one per recipe
    assert sorted(unlock.steps[0].unlocks) == ["Egg Bake", "Egg Fry"]
    assert (unlock.cookable_before, unlock.cookable_after, unlock.complete) == (0, 2, True)


async def test_the_list_is_shorter_than_everything_the_recipes_lack(db: Database) -> None:
    # Five lines, only the critical one is needed: the matcher cooks with a missing optional or two.
    await insert_recipe(
        db,
        recipe_id="s",
        name="Stew",
        ingredients=[
            line("beef"),
            line("onion", "important"),
            line("carrot", "important"),
            line("thyme", "optional"),
            line("bay leaf", "optional"),
        ],
    )
    ctx = ExploreContext(recipe_ids=["s"], pantry_names=["onion", "carrot"])
    unlock = await minimal_unlock(db, ctx)
    assert [s.name for s in unlock.steps] == ["beef"]  # not beef + thyme + bay leaf


async def test_nothing_to_buy_when_everything_is_already_cookable(db: Database) -> None:
    await insert_recipe(db, recipe_id="a", name="Toast", ingredients=[line("bread")])
    unlock = await minimal_unlock(db, ExploreContext(recipe_ids=["a"], pantry_names=["bread"]))
    assert unlock.steps == [] and unlock.complete and unlock.cookable_after == 1


async def test_a_recipe_that_breaks_a_restriction_is_never_offered(db: Database) -> None:
    await insert_recipe(
        db, recipe_id="c", name="Chicken Soup", ingredients=[line("chicken"), line("onion")], dietary_tags=[]
    )
    ctx = ExploreContext(recipe_ids=["c"], pantry_names=["onion"], dietary_restrictions=["vegetarian"])
    unlock = await minimal_unlock(db, ctx)
    assert unlock.steps == [] and unlock.recipes == 0
