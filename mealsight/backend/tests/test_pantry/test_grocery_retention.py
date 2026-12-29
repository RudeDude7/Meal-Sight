"""Superseded grocery lists are pruned when a new list is written, and only those."""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.pantry.grocery import create_grocery_list, save_plan_grocery_list
from mealsight.pantry.grocery_retention import KEEP_REPLACED_LISTS, prune_replaced_lists
from mealsight.pantry.models import (
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    MissingIngredientInput,
    RecipeMissingIngredients,
)


def _sections(*names: str) -> list[GroceryListSection]:
    return [
        GroceryListSection(
            section="produce",
            items=[
                GroceryListItem(
                    name=n,
                    quantities=[GroceryQuantity(quantity=1.0, unit=None)],
                    needed_for=["A"],
                    importance="important",
                    section="produce",
                    is_staple=False,
                    verify_note=None,
                )
                for n in names
            ],
        )
    ]


def _plan(plan_id: str) -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5, recipes=["A"]
    )


async def _counts(db: Database) -> dict[str, int]:
    rows = await db.fetch_all("SELECT status, COUNT(*) AS n FROM grocery_lists GROUP BY status")
    return {r["status"]: r["n"] for r in rows}


async def _seed(db: Database, replaced: int, *, active: int = 1, recommendation: int = 0) -> None:
    for status, n in (("replaced", replaced), ("active", active), ("recommendation", recommendation)):
        for _ in range(n):
            await db.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))


async def test_writing_a_new_plan_list_keeps_the_newest_ten_replaced_and_deletes_the_rest(
    pantry_db: Database,
) -> None:
    await _seed(pantry_db, replaced=655, active=1, recommendation=3)
    active_before = await pantry_db.fetch_one("SELECT id FROM grocery_lists WHERE status = 'active'")
    before = await _counts(pantry_db)

    await save_plan_grocery_list(_plan("p1"), _sections("pear"), pantry_db=pantry_db)

    after = await _counts(pantry_db)
    assert before == {"active": 1, "replaced": 655, "recommendation": 3}
    # the active list became replaced (+1), then everything past the newest ten went
    assert after == {"active": 1, "replaced": KEEP_REPLACED_LISTS, "recommendation": 3}
    kept = [
        r["id"]
        for r in await pantry_db.fetch_all(
            "SELECT id FROM grocery_lists WHERE status = 'replaced' ORDER BY id DESC"
        )
    ]
    assert active_before is not None and kept[0] == active_before["id"]  # the list just replaced is kept
    assert kept == sorted(kept, reverse=True) and kept[-1] > 600  # and the rest are the newest nine


async def test_a_second_write_does_not_prune_below_ten(pantry_db: Database) -> None:
    await save_plan_grocery_list(_plan("p0"), _sections("leek"), pantry_db=pantry_db)
    await _seed(pantry_db, replaced=30, active=0)

    await save_plan_grocery_list(_plan("p1"), _sections("pear"), pantry_db=pantry_db)
    await save_plan_grocery_list(_plan("p2"), _sections("plum"), pantry_db=pantry_db)

    assert (await _counts(pantry_db))["replaced"] == KEEP_REPLACED_LISTS


async def test_fewer_than_ten_replaced_lists_are_all_kept(pantry_db: Database) -> None:
    await _seed(pantry_db, replaced=4)

    deleted = await prune_replaced_lists(pantry_db)

    assert deleted == 0
    assert (await _counts(pantry_db))["replaced"] == 4


async def test_pruning_never_touches_active_or_recommendation_lists(pantry_db: Database) -> None:
    await _seed(pantry_db, replaced=40, active=1, recommendation=15)  # (a second active row cannot exist)

    deleted = await prune_replaced_lists(pantry_db)

    assert deleted == 30
    assert await _counts(pantry_db) == {"active": 1, "replaced": 10, "recommendation": 15}


async def test_a_recommendations_list_write_prunes_too(pantry_db: Database) -> None:
    await _seed(pantry_db, replaced=25, active=0)
    recipe = RecipeMissingIngredients(
        recipe_id="1",
        recipe_name="Soup",
        missing_ingredients=[
            MissingIngredientInput(name="leek", quantity=1, unit=None, importance="important")
        ],
    )

    await create_grocery_list([recipe], pantry_db, {})

    counts = await _counts(pantry_db)
    assert counts["replaced"] == KEEP_REPLACED_LISTS and counts["active"] == 1
