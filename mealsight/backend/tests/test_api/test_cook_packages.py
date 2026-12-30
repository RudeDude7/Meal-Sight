"""Cooking from packaged items with a real amount, through POST /api/cook and the real remove_items."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.amounts import settle_amounts
from tests.test_api.test_app import running_client
from tests.test_api.test_cook_quantities import MEAL, RECIPE, RealRemovalManager, pantry  # noqa: F401


async def _cook(manager: RealRemovalManager, servings: int, key: str) -> dict[str, Any]:
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook", json={"recipe_id": "52958", "servings_made": servings, "idempotency_key": key}
        )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


async def _manager(db: Database, rows: list[tuple[str, float, str | None]]) -> RealRemovalManager:
    manager = RealRemovalManager(db, rows)
    await manager.seed()
    return manager


async def _track(db: Database, name: str, size: float, remaining: float, unit: str = "g") -> None:
    # What the row holds is what the container rule makes of it (the count follows from what is left).
    settled = settle_amounts(
        quantity=None, package_amount=size, package_unit=unit, remaining_amount=remaining
    )
    await db.execute(
        "UPDATE pantry SET quantity = ?, package_amount = ?, package_unit = ?, remaining_amount = ? "
        "WHERE name = ?",
        (settled.quantity, settled.package_amount, settled.package_unit, settled.remaining_amount, name),
    )


async def _state(db: Database, name: str) -> tuple[float, float] | None:
    row = await db.fetch_one("SELECT quantity, remaining_amount FROM pantry WHERE name = ?", (name,))
    return None if row is None else (row["quantity"], row["remaining_amount"])


async def test_three_cooks_draw_a_jar_down_and_the_count_stays_at_one(pantry: Database) -> None:  # noqa: F811
    manager = await _manager(pantry, [("peanut butter", 1.0, "jar"), ("egg", 10.0, None)])
    await _track(pantry, "peanut butter", 450.0, 450.0)

    seen = []
    for i in range(3):
        body = await _cook(manager, 2, f"k{i}")  # base 4 -> half -> 0.5 cup = 129 g of peanut butter
        draw = next(d for d in body["deducted"] if d["name"] == "Peanut Butter")
        seen.append((draw["before"], draw["after"], draw["unit"], draw["containers_left"]))

    assert seen == [(450.0, 321.0, "g", 1.0), (321.0, 192.0, "g", 1.0), (192.0, 63.0, "g", 1.0)]
    assert await _state(pantry, "peanut butter") == (1.0, 63.0)


async def test_a_cook_that_wants_more_than_remains_takes_the_rest_and_says_how_short(
    pantry: Database,  # noqa: F811
) -> None:
    manager = await _manager(pantry, [("peanut butter", 1.0, "jar")])
    await _track(pantry, "peanut butter", 450.0, 100.0)

    body = await _cook(manager, 4, "short")  # 1 cup = 258 g wanted, 100 g held

    draw = body["deducted"][0]
    assert (draw["quantity_requested"], draw["quantity_removed"], draw["short_by"]) == (258.0, 100.0, 158.0)
    assert await _state(pantry, "peanut butter") is None  # empty: the row is gone


async def test_emptying_one_jar_with_another_in_reserve_leaves_one_jar(pantry: Database) -> None:  # noqa: F811
    manager = await _manager(pantry, [("peanut butter", 2.0, "jar")])
    await _track(pantry, "peanut butter", 450.0, 700.0)  # 250 in the open jar, 450 in the sealed one

    body = await _cook(manager, 4, "reserve")  # 258 g: empties the open jar, then 8 g from the next

    draw = body["deducted"][0]
    assert (draw["before"], draw["after"], draw["containers_left"], draw["short_by"]) == (
        700.0,
        442.0,
        1.0,
        0.0,
    )
    assert await _state(pantry, "peanut butter") == (1.0, 442.0)


async def test_a_count_against_a_tracked_weight_deducts_a_typical_size_and_says_it_is_one(
    pantry: Database,  # noqa: F811
) -> None:
    manager = await _manager(pantry, [("egg", 12.0, "carton")])
    await _track(pantry, "egg", 600.0, 600.0)  # a carton of eggs by weight; the recipe says "1 egg"

    body = await _cook(manager, 4, "eggs")

    egg = next(d for d in body["deducted"] if d["name"] == "Egg")
    assert egg["approximate"] is True  # USDA: 1 large egg = 50 g, a typical size and not a measurement
    assert (egg["before"], egg["after"]) == (600.0, 550.0)
    assert await _state(pantry, "egg") == (1.0, 550.0)  # one carton in play, 550 g left of it


async def test_a_count_with_no_typical_size_is_still_reported_not_guessed(
    pantry: Database,  # noqa: F811
) -> None:
    recipe = {**RECIPE, "ingredients": [{"name": "Cashew Nut", "quantity": 12.0, "unit": None}]}
    manager = RealRemovalManager(pantry, [("cashew nut", 1.0, "bag")], recipe=recipe)
    await manager.seed()
    await _track(pantry, "cashew nut", 200.0, 200.0)

    body = await _cook(manager, 4, "nuts")

    skipped = next(s for s in body["skipped"] if s["reason"] == "cannot_convert")
    assert (skipped["pantry_quantity"], skipped["pantry_unit"]) == (200.0, "g")
    assert (
        skipped["would_work_unit"] is None
    )  # neither g nor ml can say what a nut weighs: nothing to suggest
    assert await _state(pantry, "cashew nut") == (1.0, 200.0)  # untouched


async def test_an_ingredient_with_no_density_cannot_convert_and_is_left_alone(
    pantry: Database,  # noqa: F811
) -> None:
    syrup_recipe = {**RECIPE, "ingredients": [{"name": "Mystery Syrup", "quantity": 1.0, "unit": "cup"}]}
    manager = RealRemovalManager(pantry, [("mystery syrup", 1.0, "bottle")], recipe=syrup_recipe)
    await manager.seed()
    await _track(pantry, "mystery syrup", 500.0, 500.0)

    body = await _cook(manager, 4, "nodensity")

    assert [s["reason"] for s in body["skipped"]] == ["cannot_convert"]
    # A cup is a volume: it converts to ml exactly, with no density, so the receipt can say what WOULD work.
    assert body["skipped"][0]["would_work_unit"] == "ml"
    assert await _state(pantry, "mystery syrup") == (1.0, 500.0)


async def test_the_same_line_comes_off_a_row_tracked_in_the_unit_that_converts(
    pantry: Database,  # noqa: F811
) -> None:
    syrup_recipe = {**RECIPE, "ingredients": [{"name": "Mystery Syrup", "quantity": 1.0, "unit": "cup"}]}
    manager = RealRemovalManager(pantry, [("mystery syrup", 1.0, "bottle")], recipe=syrup_recipe)
    await manager.seed()
    await _track(pantry, "mystery syrup", 500.0, 500.0, unit="ml")

    body = await _cook(manager, 4, "inml")

    assert body["skipped"] == []
    assert (await _state(pantry, "mystery syrup") or (0, 500.0))[1] < 500.0


@pytest.mark.parametrize(("servings", "eggs_left"), [(2, 9.0), (4, 9.0), (8, 8.0)])
async def test_an_egg_is_not_split_so_half_an_egg_takes_a_whole_one(
    pantry: Database,  # noqa: F811
    servings: int,
    eggs_left: float,
) -> None:
    manager = await _manager(pantry, [("egg", 10.0, None)])

    await _cook(manager, servings, f"c{servings}")

    assert await _state(pantry, "egg") == (eggs_left, None)
