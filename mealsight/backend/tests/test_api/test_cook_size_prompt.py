"""A cook that cannot take a line off a row because the row has no container amount says so, and names the row
(so the receipt can ask for the size); a line that states its own weight draws from a tracked container."""

from __future__ import annotations

from typing import Any

from mealsight.db.connection import Database
from tests.corpus import requires_seeded_corpus
from tests.test_api.test_app import running_client
from tests.test_api.test_cook_quantities import RECIPE, RealRemovalManager, pantry  # noqa: F401


def _recipe(*lines: dict[str, Any]) -> dict[str, Any]:
    return {**RECIPE, "ingredients": list(lines)}


async def _cook(
    db: Database, rows: list[tuple[str, float | None, str | None]], recipe: dict[str, Any]
) -> Any:
    manager = RealRemovalManager(db, rows, recipe=recipe)  # type: ignore[arg-type]
    await manager.seed()
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook", json={"recipe_id": "52958", "servings_made": 4, "idempotency_key": "size-prompt"}
        )
    assert response.status_code == 200
    return response.json()


async def test_a_row_with_no_amount_is_named_so_the_receipt_can_ask_for_its_size(
    pantry: Database,  # noqa: F811
) -> None:
    body = await _cook(
        pantry, [("sugar", 1.0, "bag")], _recipe({"name": "Sugar", "quantity": 0.5, "unit": "cup"})
    )

    (skip,) = body["skipped"]
    assert skip["reason"] == "unit_mismatch"
    row = await pantry.fetch_one("SELECT id FROM pantry WHERE name = 'sugar'")
    assert row is not None
    assert (skip["pantry_item_id"], skip["pantry_name"], skip["size_unit"]) == (row["id"], "sugar", "g")
    assert skip["size_units"] == ["g", "ml"]  # sugar has a density: a size in either would convert


async def test_a_bottle_or_carton_is_asked_for_in_ml_and_a_bag_in_grams(pantry: Database) -> None:  # noqa: F811
    body = await _cook(
        pantry,
        [("milk", 1.0, "carton")],
        _recipe({"name": "Milk", "quantity": 1.0, "unit": "cup"}),
    )
    assert body["skipped"][0]["size_unit"] == "ml"


async def test_the_sizes_offered_are_only_the_ones_that_would_convert(pantry: Database) -> None:  # noqa: F811
    """A cup of something with no density converts to ml and to nothing else: asking for grams would only turn
    "no size" into "cannot convert", so only ml is offered."""
    body = await _cook(
        pantry,
        [("mystery powder", 1.0, "bag")],
        _recipe({"name": "Mystery Powder", "quantity": 1.0, "unit": "cup"}),
    )
    (skip,) = body["skipped"]
    assert (skip["size_unit"], skip["size_units"]) == ("ml", ["ml"])


async def test_a_count_with_no_weight_anywhere_is_not_asked_about(pantry: Database) -> None:  # noqa: F811
    body = await _cook(
        pantry,
        [("mystery thing", 1.0, "bag")],
        _recipe({"name": "Mystery Thing", "quantity": 2.0, "unit": None}),
    )
    (skip,) = body["skipped"]
    assert "size_unit" not in skip and "pantry_item_id" not in skip


async def test_a_row_with_an_unknown_quantity_is_not_asked_about(pantry: Database) -> None:  # noqa: F811
    body = await _cook(
        pantry, [("sugar", None, "bag")], _recipe({"name": "Sugar", "quantity": 0.5, "unit": "cup"})
    )
    assert all("size_unit" not in skip for skip in body["skipped"])


async def test_a_tin_that_states_its_weight_comes_off_a_row_tracked_in_grams(
    pantry: Database,  # noqa: F811
) -> None:
    """ "1 (400g) tin" against tins tracked as 400 g each: 400 g comes off, exactly, not "cannot convert"."""
    rows: list[tuple[str, float | None, str | None]] = [("tomato", 3.0, "tin")]
    line = {
        "name": "Chopped tomatoes",
        "quantity": 1.0,
        "unit": "tin",
        "stated_amount": 400.0,
        "stated_unit": "g",
        "raw_measure": "1 (400g) tin",
    }
    manager = RealRemovalManager(pantry, rows, recipe=_recipe(line), synonyms={"chopped tomatoes": "tomato"})  # type: ignore[arg-type]
    await manager.seed()
    await pantry.execute(
        "UPDATE pantry SET package_amount = 400, package_unit = 'g', remaining_amount = 1200 "
        "WHERE name = 'tomato'"
    )
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook", json={"recipe_id": "52958", "servings_made": 2, "idempotency_key": "tin-stated"}
        )
    body = response.json()

    assert body["skipped"] == []
    (draw,) = body["deducted"]
    assert (draw["before"], draw["after"], draw["unit"], draw["approximate"]) == (1200.0, 800.0, "g", False)
    assert draw["containers_left"] == 2.0  # half the servings, but a tin is opened whole


@requires_seeded_corpus
async def test_the_sizes_needed_endpoint_lists_the_rows_a_size_would_help_most_used_first() -> None:
    from mealsight.agent.mcp_client import ToolCallResult
    from tests.test_api.test_app import FakeManager

    rows = [
        {"id": 1, "name": "sugar", "quantity": 1.0, "unit": "bag", "package_amount": None},
        {"id": 2, "name": "egg", "quantity": 6.0, "unit": "count", "package_amount": None},
        {"id": 3, "name": "flour", "quantity": 1.0, "unit": "bag", "package_amount": 1000.0},
    ]
    manager = FakeManager(
        {("pantry_manager", "get_pantry"): ToolCallResult(success=True, data={"items": rows})}
    )
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/pantry/sizes-needed")
    body = response.json()
    assert response.status_code == 200
    names = [item["name"] for item in body["items"]]
    assert body["count"] == len(names) and "egg" not in names and "flour" not in names
    assert names[:1] == ["sugar"] and body["items"][0]["recipes_affected"] > 1
