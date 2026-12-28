"""What POST /api/cook actually takes out of the pantry, with the REAL remove_items on a temp pantry.

The reported cook: Peanut Butter Cookies (base 4 servings: 1 cup peanut butter, 1 egg) against a pantry that
holds 2 jars of peanut butter and 9 eggs. The recipe's own quantities, scaled by servings made over base,
are what is asked for; a quantity in a different unit is never subtracted."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.pantry.models import RemovalItemInput
from mealsight.pantry.remove import remove_items
from tests.test_api.test_app import FakeManager, running_client

RECIPE = {
    "id": "52958",
    "name": "Peanut Butter Cookies",
    "cuisine": None,
    "meal_type": None,
    "servings_base": 4,
    "ingredients": [
        {"name": "Peanut Butter", "quantity": 1.0, "unit": "cup"},
        {"name": "Sugar", "quantity": 0.5, "unit": "cup"},
        {"name": "Egg", "quantity": 1.0, "unit": None},
        {"name": "Tomato", "quantity": 1.0, "unit": None},
    ],
}
MEAL = {
    "id": 1,
    "recipe_id": "52958",
    "recipe_name": "Peanut Butter Cookies",
    "cuisine": None,
    "meal_type": None,
    "date": "2026-12-13",
    "rating": None,
    "servings_made": 4,
    "ingredients_used": None,
    "notes": None,
    "cooked_at": "2026-12-13T00:00:00",
}


@pytest.fixture
async def pantry(tmp_path: Any) -> AsyncIterator[Database]:
    db = Database(tmp_path / "p.db", name="pantry", schema_path=SCHEMA_DIR / "pantry.sql")
    await init_database(db, db.schema_path)
    yield db
    await db.close()


class RealRemovalManager(FakeManager):
    """FakeManager whose pantry tools run the real functions against the temp pantry."""

    def __init__(
        self,
        db: Database,
        rows: list[tuple[str, float, str | None]],
        recipe: dict[str, Any] | None = None,
        matched: list[dict[str, Any]] | None = None,
        synonyms: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            {
                ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data=recipe or RECIPE),
                ("user_intelligence", "log_meal"): ToolCallResult(success=True, data=MEAL),
                (
                    "recipe_engine",
                    "match_ingredients",
                ): ToolCallResult(
                    success=True,
                    data={"matched_items": matched or [{"name": r[0].title()} for r in rows]},
                ),
            }
        )
        self.db = db
        self.rows = rows
        self.synonyms = synonyms or {}

    async def seed(self) -> None:
        for name, quantity, unit in self.rows:
            await self.db.execute(
                "INSERT INTO pantry (name, quantity, unit, category) VALUES (?, ?, ?, 'other')",
                (name, quantity, unit),
            )

    async def call_tool(
        self, server: str, tool_name: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if (server, tool_name) == ("pantry_manager", "get_pantry"):
            rows = await self.db.fetch_all("SELECT * FROM pantry")
            return ToolCallResult(success=True, data={"items": [dict(r) for r in rows]})
        if (server, tool_name) == ("pantry_manager", "remove_items"):
            items = [RemovalItemInput(**i) for i in (arguments or {})["items"]]
            result = await remove_items(items, pantry_db=self.db, synonym_map=self.synonyms)
            return ToolCallResult(success=True, data=result.model_dump(mode="json"))
        return await super().call_tool(server, tool_name, arguments)


async def _cook(pantry: Database, rows: list[tuple[str, float, str | None]], servings: int) -> Any:
    manager = RealRemovalManager(pantry, rows)
    await manager.seed()
    async with running_client(manager) as (client, _m):
        response = await client.post("/api/cook", json={"recipe_id": "52958", "servings_made": servings})
    assert response.status_code == 200
    return response.json()


async def _qty(pantry: Database, name: str) -> float | None:
    row = await pantry.fetch_one("SELECT quantity FROM pantry WHERE name = ?", (name,))
    return None if row is None else row["quantity"]


async def test_countable_units_are_deducted_by_the_recipes_quantity_scaled_by_servings(
    pantry: Database,
) -> None:
    body = await _cook(pantry, [("egg", 10.0, None)], servings=8)  # base 4 -> double -> 2 eggs

    assert {d["name"]: d["quantity_removed"] for d in body["deducted"]} == {"Egg": 2.0}
    assert await _qty(pantry, "egg") == 8.0  # 10 - 2


async def test_two_servings_deduct_half_the_base_an_egg_rounds_up_and_a_tomato_does_not(
    pantry: Database,
) -> None:
    rows = [("peanut butter", 3.0, "cup"), ("egg", 10.0, None), ("tomato", 5.0, None), ("sugar", 5.0, "cup")]
    two = await _cook(pantry, rows, servings=2)
    assert {d["name"]: d["quantity_removed"] for d in two["deducted"]} == {
        "Peanut Butter": 0.5,
        "Egg": 1.0,  # half an egg is not cracked: a whole one comes off
        "Tomato": 0.5,  # a tomato is divisible: the ledger loses exactly what was used
        "Sugar": 0.25,
    }
    egg = next(d for d in two["deducted"] if d["name"] == "Egg")
    assert egg["needed_exactly"] == 0.5  # the receipt can say why one came off
    assert next(d for d in two["deducted"] if d["name"] == "Tomato")["needed_exactly"] is None


async def test_a_unit_mismatch_deducts_nothing_and_says_why(pantry: Database) -> None:
    body = await _cook(pantry, [("peanut butter", 2.0, "jar"), ("egg", 10.0, None)], servings=4)

    assert await _qty(pantry, "peanut butter") == 2.0  # untouched: 1 cup is not 1 jar
    assert await _qty(pantry, "egg") == 9.0
    skipped = {s["name"]: s for s in body["skipped"]}
    assert skipped["Peanut Butter"]["reason"] == "unit_mismatch"
    assert skipped["Peanut Butter"]["recipe_unit"] == "cup"
    assert skipped["Peanut Butter"]["pantry_unit"] == "jar"
    assert "Peanut Butter" not in {d["name"] for d in body["deducted"]}


async def test_wanting_more_than_the_pantry_holds_clamps_and_reports_the_shortfall(pantry: Database) -> None:
    body = await _cook(pantry, [("egg", 1.0, None)], servings=12)  # base 4 -> triple -> 3 eggs, 1 held

    egg = body["deducted"][0]
    assert (egg["quantity_requested"], egg["quantity_removed"], egg["short_by"]) == (3.0, 1.0, 2.0)
    assert await _qty(pantry, "egg") is None  # used up and removed, never negative


async def test_a_countable_tail_under_the_floor_is_used_up_and_the_receipt_says_what_it_held(
    pantry: Database,
) -> None:
    body = await _cook(pantry, [("tomato", 0.3, None)], servings=1)  # needs 0.25: 0.05 is left, under 1/16

    tomato = body["deducted"][0]
    assert (tomato["before"], tomato["quantity_removed"], tomato["after"], tomato["used_up"]) == (
        0.3,
        0.25,
        0.0,
        True,
    )
    assert await _qty(pantry, "tomato") is None


async def test_a_quarter_of_a_tomato_leaves_four_and_three_quarters(pantry: Database) -> None:
    body = await _cook(pantry, [("tomato", 5.0, None)], servings=1)
    tomato = body["deducted"][0]
    assert (tomato["quantity_removed"], tomato["used_up"], tomato["needed_exactly"]) == (0.25, False, None)
    assert await _qty(pantry, "tomato") == 4.75
