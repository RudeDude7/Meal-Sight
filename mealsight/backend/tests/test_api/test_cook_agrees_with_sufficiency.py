"""A recipe shown as sufficient cannot come up short when cooked, and a short one really does.

The sufficiency display and the deduction (POST /api/cook with the real remove_items) share their scaling and
their rules; this proves the two agree line by line across servings, countables, plain quantities and packaged
amounts."""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.sufficiency import check_sufficiency
from tests.test_api.test_app import running_client
from tests.test_api.test_cook_quantities import RECIPE, RealRemovalManager, pantry  # noqa: F401

LINES = [
    {"name": "Peanut Butter", "quantity": 1.0, "unit": "cup", "importance": "critical"},
    {"name": "Sugar", "quantity": 0.5, "unit": "cup", "importance": "important"},
    {"name": "Egg", "quantity": 1.0, "unit": None, "importance": "important"},
]
MATCHED = [
    {"name": "peanut butter", "recipe_name": "Peanut Butter"},
    {"name": "sugar", "recipe_name": "Sugar"},
    {"name": "egg", "recipe_name": "Egg"},
]


@pytest.mark.parametrize("servings", [1, 2, 3, 4, 6, 8, 12])
@pytest.mark.parametrize("eggs", [1.0, 2.0, 3.0, 10.0])
@pytest.mark.parametrize("sugar_cups", [0.1, 0.25, 0.5, 5.0])
@pytest.mark.parametrize("jar_left", [50.0, 129.0, 258.0, 450.0])
async def test_what_the_display_calls_sufficient_cooks_without_a_shortfall(
    pantry: Database,  # noqa: F811
    servings: int,
    eggs: float,
    sugar_cups: float,
    jar_left: float,
) -> None:
    rows = [("peanut butter", 1.0, "jar"), ("sugar", sugar_cups, "cup"), ("egg", eggs, None)]
    manager = RealRemovalManager(pantry, rows)
    await manager.seed()
    await pantry.execute(
        "UPDATE pantry SET package_amount = 450, package_unit = 'g', remaining_amount = ? "
        "WHERE name = 'peanut butter'",
        (jar_left,),
    )
    stock = [dict(r) for r in await pantry.fetch_all("SELECT * FROM pantry")]
    shown = check_sufficiency(LINES, MATCHED, stock, servings=servings, servings_base=RECIPE["servings_base"])  # type: ignore[arg-type]
    verdict = {s.name: s.status for s in [*shown.short, *shown.not_checked]}

    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook",
            json={
                "recipe_id": "52958",
                "servings_made": servings,
                "idempotency_key": f"k{servings}{eggs}{sugar_cups}{jar_left}",
            },
        )
    assert response.status_code == 200
    cooked: dict[str, Any] = {d["name"]: d for d in response.json()["deducted"]}

    for name in ("Peanut Butter", "Sugar", "Egg"):
        short_when_cooked = cooked[name]["short_by"] > 0
        shown_short = verdict.get(name) == "short"
        assert shown_short == short_when_cooked, (
            name,
            servings,
            eggs,
            sugar_cups,
            jar_left,
            cooked[name],
            verdict,
        )


SYN = {"flour": "all purpose flour"}
SYN_LINES = [
    {"name": "Flour", "quantity": 2.0, "unit": "cup", "importance": "critical"},
    {"name": "Chicken", "quantity": 2.0, "unit": None, "importance": "critical"},
]
SYN_MATCHED = [
    {"name": "all purpose flour", "recipe_name": "Flour"},
    {"name": "chicken", "recipe_name": "Chicken"},
]


@pytest.mark.parametrize("servings", [1, 2, 4, 8])
@pytest.mark.parametrize("flour_cups", [0.25, 1.0, 2.0, 9.0])
@pytest.mark.parametrize("thighs", [1.0, 2.0, 4.0, 9.0])
@pytest.mark.parametrize("tracked_grams", [None, 100.0, 240.0, 1000.0])
async def test_agreement_holds_for_synonym_and_more_specific_lines_too(
    pantry: Database,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    servings: int,
    flour_cups: float,
    thighs: float,
    tracked_grams: float | None,
) -> None:
    """The lines that used to be skipped silently ("Flour" against "all purpose flour", "Chicken" against a
    chicken thigh) are deducted now, so the display and the cook must agree on them as on any other."""

    async def synonyms(_db: object) -> dict[str, str]:
        return SYN

    monkeypatch.setattr("mealsight.api.routers.cook.load_synonym_map", synonyms)
    recipe = {**RECIPE, "servings_base": 4, "ingredients": SYN_LINES}
    manager = RealRemovalManager(
        pantry,
        [("all purpose flour", flour_cups, "cup"), ("chicken thigh", thighs, None)],
        recipe=recipe,
        matched=SYN_MATCHED,
        synonyms=SYN,
    )
    await manager.seed()
    if tracked_grams is not None:  # flour as a bag with a stated amount instead
        await pantry.execute(
            "UPDATE pantry SET package_amount = 1000, package_unit = 'g', remaining_amount = ?, "
            "quantity = 1, unit = 'bag' WHERE name = 'all purpose flour'",
            (tracked_grams,),
        )
    stock = [dict(r) for r in await pantry.fetch_all("SELECT * FROM pantry")]
    shown = check_sufficiency(SYN_LINES, SYN_MATCHED, stock, servings=servings, servings_base=4)
    verdict = {s.name: s.status for s in [*shown.short, *shown.not_checked]}

    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/cook", json={"recipe_id": "52958", "servings_made": servings, "idempotency_key": "k"}
        )
    assert response.status_code == 200
    body = response.json()
    cooked: dict[str, Any] = {d["name"]: d for d in body["deducted"]}

    assert body["skipped"] == [], body["skipped"]  # neither line is silently dropped any more
    for shown_name, cooked_name in (("Flour", "Flour"), ("Chicken", "chicken thigh")):
        assert (verdict.get(shown_name) == "short") == (cooked[cooked_name]["short_by"] > 0), (
            shown_name,
            servings,
            flour_cups,
            thighs,
            tracked_grams,
            cooked[cooked_name],
            verdict,
        )
