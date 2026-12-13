"""POST /api/recommend/explore: stateless, local, writes nothing."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.matching.substitutions import reset_substitution_cache
from mealsight.matching.synonyms import reset_synonym_cache
from tests.test_api.test_app import running_client
from tests.test_matching.test_explore import seed


@pytest.fixture
async def recipe_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Database]:
    reset_synonym_cache()
    reset_substitution_cache()
    db = Database(tmp_path / "recipes_test.db", name="recipes", schema_path=SCHEMA_DIR / "recipes.sql")
    await init_database(db, db.schema_path)
    await seed(db)
    monkeypatch.setattr("mealsight.api.routers.recommend.get_recipe_db", lambda: db)
    yield db
    await db.close()


BODY = {
    "recipe_ids": ["cookies", "omelette", "chicken"],
    "pantry_names": ["peanut butter", "flour", "butter", "onion", "carrot"],
    "dietary_restrictions": ["vegetarian"],
}


async def test_explore_returns_the_transition_and_reports_a_dropped_tick(recipe_db: Database) -> None:
    async with running_client() as (client, manager):
        one = await client.post("/api/recommend/explore", json={"explore": BODY, "ticked": ["eggs"]})
        two = await client.post(
            "/api/recommend/explore", json={"explore": BODY, "ticked": ["eggs", "sugar", "chicken"]}
        )
    assert one.status_code == 200 and one.json()["cookable"] == []
    result = two.json()
    assert [r["name"] for r in result["cookable"]] == ["Peanut Butter Cookies"]
    assert result["dropped_ticks"] == [{"name": "chicken", "reason": "it is not vegetarian"}]
    assert isinstance(result["elapsed_ms"], float)
    assert manager.calls == [], "no MCP call, so no model and no pantry write"


async def test_an_absurd_number_of_ticks_is_refused_up_front(recipe_db: Database) -> None:
    async with running_client() as (client, _manager):
        reply = await client.post(
            "/api/recommend/explore", json={"explore": BODY, "ticked": [f"item {i}" for i in range(201)]}
        )
    assert reply.status_code == 422
