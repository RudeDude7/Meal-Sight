"""At most one active grocery list (schema-enforced), recommendation lists pruned, a stale stock a no-op."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import create_grocery_list, get_grocery_list, save_plan_grocery_list
from mealsight.pantry.grocery_edit import add_grocery_item
from mealsight.pantry.grocery_retention import (
    KEEP_RECOMMENDATION_LISTS,
    KEEP_REPLACED_LISTS,
    prune_recommendation_lists,
)
from mealsight.pantry.grocery_suggest import stock_grocery_items
from mealsight.pantry.models import (
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    MissingIngredientInput,
    RecipeMissingIngredients,
)

_S: dict[str, str] = {}


def _recipe(*names: str) -> list[RecipeMissingIngredients]:
    return [
        RecipeMissingIngredients(
            recipe_id="r",
            recipe_name="Soup",
            missing_ingredients=[
                MissingIngredientInput(name=n, quantity=None, unit=None, importance="important")
                for n in names
            ],
        )
    ]


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5)


def _sections(*names: str) -> list[GroceryListSection]:
    items = [
        GroceryListItem(
            name=n,
            quantities=[GroceryQuantity(quantity=1, unit=None)],
            needed_for=["A"],
            importance="important",
            section="produce",
            is_staple=False,
            verify_note=None,
        )
        for n in names
    ]
    return [GroceryListSection(section="produce", items=items)]


async def _counts(db: Database) -> dict[str, int]:
    rows = await db.fetch_all("SELECT status, COUNT(*) AS n FROM grocery_lists GROUP BY status")
    return {r["status"]: r["n"] for r in rows}


# ---- 3: one active list ---------------------------------------------------------------------------------


async def test_three_recommendations_in_a_row_leave_exactly_one_active_list(pantry_db: Database) -> None:
    for name in ("basil", "thyme", "sage"):
        await create_grocery_list(_recipe(name), pantry_db, _S)

    assert await _counts(pantry_db) == {"active": 1, "replaced": 2}
    shown = await get_grocery_list(pantry_db=pantry_db)
    assert shown is not None and [i.name for s in shown.sections for i in s.items] == ["sage"]


async def test_what_the_user_typed_still_carries_across_a_new_recommendation(pantry_db: Database) -> None:
    await create_grocery_list(_recipe("basil"), pantry_db, _S)
    await add_grocery_item("honey", pantry_db=pantry_db, synonym_map=_S)
    await create_grocery_list(_recipe("thyme"), pantry_db, _S)
    shown = await get_grocery_list(pantry_db=pantry_db)
    assert shown is not None and sorted(i.name for s in shown.sections for i in s.items) == ["honey", "thyme"]


async def test_a_second_active_row_is_impossible_not_merely_unintended(pantry_db: Database) -> None:
    await create_grocery_list(_recipe("basil"), pantry_db, _S)
    with pytest.raises(sqlite3.IntegrityError):
        await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES ('active', '[]')")
    # other statuses are unrestricted: many replaced and recommendation rows are fine
    for status in ("replaced", "replaced", "recommendation", "recommendation"):
        await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))


async def test_a_database_that_already_holds_several_active_lists_is_repaired_when_it_starts(
    tmp_path: Path,
) -> None:
    """The real shape of the problem: rows written before the rule existed. The newest stays active."""
    path = tmp_path / "old_pantry.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE grocery_lists (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, status TEXT DEFAULT 'active', "
            "estimated_total_cost REAL, items TEXT NOT NULL, plan TEXT)"
        )
        for status in ("active", "active", "recommendation", "active", "replaced"):
            conn.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))
    db = Database(path, "pantry", SCHEMA_DIR / "pantry.sql")
    try:
        await init_database(db, db.schema_path)
        rows = await db.fetch_all("SELECT id, status FROM grocery_lists ORDER BY id")
        assert [(r["id"], r["status"]) for r in rows] == [
            (1, "replaced"),
            (2, "replaced"),
            (3, "recommendation"),
            (4, "active"),
            (5, "replaced"),
        ]
        with pytest.raises(sqlite3.IntegrityError):
            await db.execute("INSERT INTO grocery_lists (status, items) VALUES ('active', '[]')")
        await init_database(db, db.schema_path)  # and starting again changes nothing
        assert len(await db.fetch_all("SELECT 1 FROM grocery_lists WHERE status = 'active'")) == 1
    finally:
        await db.close()


# ---- 4: recommendation lists are pruned ------------------------------------------------------------------


@pytest.mark.parametrize(("have", "left"), [(0, 0), (9, 9), (10, 10), (11, 10), (25, 10)])
async def test_recommendation_lists_keep_the_newest_ten_and_nothing_else_is_touched(
    pantry_db: Database, have: int, left: int
) -> None:
    for _ in range(have):
        await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES ('recommendation', '[]')")
    for status in ("replaced", "replaced", "active"):
        await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))

    deleted = await prune_recommendation_lists(pantry_db)

    assert deleted == have - left and KEEP_RECOMMENDATION_LISTS == 10 == KEEP_REPLACED_LISTS
    counts = await _counts(pantry_db)
    assert counts.get("recommendation", 0) == left and counts["replaced"] == 2 and counts["active"] == 1
    ids = [
        r["id"]
        for r in await pantry_db.fetch_all("SELECT id FROM grocery_lists WHERE status='recommendation'")
    ]
    assert ids == sorted(ids)[-left:] if left else ids == []  # the newest ones survive


async def test_recommendations_made_beside_a_plan_no_longer_pile_up(pantry_db: Database) -> None:
    await save_plan_grocery_list(_plan(), _sections("milk"), pantry_db=pantry_db)
    for i in range(14):
        await create_grocery_list(_recipe(f"herb{i}"), pantry_db, _S)
    counts = await _counts(pantry_db)
    assert counts == {"active": 1, "recommendation": KEEP_RECOMMENDATION_LISTS}


# ---- 8: a stale second stock is a no-op --------------------------------------------------------------------


async def test_stocking_a_line_twice_on_a_list_with_no_plan_is_a_no_op_and_the_pantry_is_added_to_once(
    pantry_db: Database,
) -> None:
    made = await create_grocery_list(_recipe("basil", "thyme"), pantry_db, _S)
    item = ConfirmItem(name="basil", quantity=1, unit="jar", category="auto")

    first, _result, skipped_first = await stock_grocery_items(made.id, [item], pantry_db, _S)
    again, result, skipped_again = await stock_grocery_items(made.id, [item], pantry_db, _S)

    assert skipped_first == [] and skipped_again == ["basil"]
    assert result.outcomes == [] and [i.name for s in again.sections for i in s.items] == ["thyme"]
    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'basil'")
    assert row is not None and row["quantity"] == 1  # added once
    assert [i.name for s in first.sections for i in s.items] == ["thyme"]


async def test_a_name_that_is_neither_on_the_list_nor_in_the_pantry_is_still_an_error(
    pantry_db: Database,
) -> None:
    made = await create_grocery_list(_recipe("basil"), pantry_db, _S)
    with pytest.raises(PantryEditError) as missing:
        await stock_grocery_items(
            made.id, [ConfirmItem(name="saffron", quantity=1, unit="jar", category="auto")], pantry_db, _S
        )
    assert missing.value.code == "not_found"
