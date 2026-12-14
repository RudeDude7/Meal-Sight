"""A recipe line that MATCHED the pantry must also be deducted from it, whatever the two call the
ingredient.

The matcher resolves "Flour" (recipe) and "all purpose flour" (pantry) to one ingredient, so the
recipe counts as having flour. The deduction used to compare the recipe's own spelling with the
pantry's canonical name, found no such line and skipped it silently ("not_in_recipe"), so cooking a
recipe left the flour untouched.
"""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.db.connection import Database
from tests.test_api.test_app import running_client
from tests.test_api.test_cook_quantities import RECIPE, RealRemovalManager, pantry  # noqa: F401

SYNONYMS = {"flour": "all purpose flour", "plain flour": "all purpose flour"}


def recipe(*lines: dict[str, Any], base: int = 4) -> dict[str, Any]:
    return {**RECIPE, "servings_base": base, "ingredients": list(lines)}


def line(name: str, quantity: float | None, unit: str | None = None) -> dict[str, Any]:
    return {"name": name, "quantity": quantity, "unit": unit, "importance": "important"}


async def cook(
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    rec: dict[str, Any],
    rows: list[tuple[str, float, str | None]],
    matched: list[dict[str, Any]],
    servings: int = 4,
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async def synonyms(_db: object) -> dict[str, str]:
        return SYNONYMS

    monkeypatch.setattr("mealsight.api.routers.cook.load_synonym_map", synonyms)
    manager = RealRemovalManager(db, rows, recipe=rec, matched=matched, synonyms=SYNONYMS)
    await manager.seed()
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook",
            json={"recipe_id": "52958", "servings_made": servings, "idempotency_key": "k", **(body or {})},
        )
    assert response.status_code == 200
    result: dict[str, Any] = response.json()
    return result


async def left(db: Database, name: str) -> float | None:
    row = await db.fetch_one("SELECT quantity, remaining_amount FROM pantry WHERE name = ?", (name,))
    return (
        None
        if row is None
        else (row["remaining_amount"] if row["remaining_amount"] is not None else row["quantity"])
    )


async def test_flour_in_the_recipe_is_deducted_from_all_purpose_flour_in_the_pantry(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Flour", 3, "cup")),
        [("all purpose flour", 5.0, "cup")],
        [{"name": "all purpose flour", "recipe_name": "Flour"}],
    )

    assert result["skipped"] == []  # it used to be skipped as "not_in_recipe"
    assert [(d["name"], d["quantity_removed"], d["unit"]) for d in result["deducted"]] == [
        ("Flour", 3.0, "cup")
    ]
    assert await left(pantry, "all purpose flour") == 2.0


async def test_the_synonym_is_found_even_when_the_match_does_not_carry_the_recipes_spelling(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Plain Flour", 2, "cup")),
        [("all purpose flour", 5.0, "cup")],
        [{"name": "all purpose flour"}],
    )

    assert result["skipped"] == []
    assert await left(pantry, "all purpose flour") == 3.0


async def test_a_packaged_amount_is_drawn_through_the_synonym_in_grams(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [("all purpose flour", 1.0, "bag")]
    manager_rows = rows

    async def seeded(db: Database) -> None:
        await db.execute(
            "UPDATE pantry SET package_amount = 1000, package_unit = 'g', remaining_amount = 1000 "
            "WHERE name = 'all purpose flour'"
        )

    async def synonyms(_db: object) -> dict[str, str]:
        return SYNONYMS

    monkeypatch.setattr("mealsight.api.routers.cook.load_synonym_map", synonyms)
    manager = RealRemovalManager(
        pantry,
        manager_rows,
        recipe=recipe(line("Flour", 1, "cup")),
        matched=[{"name": "all purpose flour", "recipe_name": "Flour"}],
        synonyms=SYNONYMS,
    )
    await manager.seed()
    await seeded(pantry)
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook", json={"recipe_id": "52958", "servings_made": 4, "idempotency_key": "k"}
        )

    draw = response.json()["deducted"][0]
    assert (draw["unit"], draw["quantity_removed"]) == ("g", 120.0)  # 1 cup of flour = 120 g
    assert await left(pantry, "all purpose flour") == 880.0


async def test_a_more_specific_pantry_item_is_the_one_deducted_from(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Chicken", 2)),
        [("chicken thigh", 5.0, None)],
        [{"name": "chicken", "recipe_name": "Chicken"}],
    )

    assert result["skipped"] == []  # it used to be skipped as "not_in_pantry"
    assert await left(pantry, "chicken thigh") == 3.0


async def test_a_name_the_caller_supplies_resolves_the_same_way(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Flour", 1, "cup")),
        [("all purpose flour", 5.0, "cup")],
        [],
        body={"ingredients_used": ["flour"]},
    )

    assert result["skipped"] == []
    assert await left(pantry, "all purpose flour") == 4.0


async def test_something_the_recipe_did_not_use_is_still_never_deducted(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Flour", 1, "cup")),
        [("all purpose flour", 5.0, "cup"), ("saffron", 3.0, "jar")],
        [],
        body={"ingredients_used": ["saffron"]},
    )

    assert result["skipped"] == [{"name": "saffron", "reason": "not_in_recipe"}]
    assert await left(pantry, "saffron") == 3.0


async def test_an_ingredient_the_pantry_really_lacks_is_still_not_deducted(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = await cook(
        pantry,
        monkeypatch,
        recipe(line("Flour", 1, "cup")),
        [("salt", 1.0, "jar")],
        [],
        body={"ingredients_used": ["flour"]},
    )

    assert result["skipped"] == [{"name": "flour", "reason": "not_in_pantry"}]
