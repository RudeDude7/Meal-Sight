"""A stocked plan line stays off the list only while the pantry still holds what answered it."""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.grocery import GroceryList, get_grocery_list, save_plan_grocery_list
from mealsight.pantry.grocery_edit import add_grocery_item
from mealsight.pantry.grocery_suggest import mark_lines_bought, stock_grocery_items
from mealsight.pantry.models import GroceryListItem, GroceryListSection, GroceryPlanInfo, GroceryQuantity

_SYN: dict[str, str] = {}


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5, recipes=["A"]
    )


def _sections(*names: str) -> list[GroceryListSection]:
    items = [
        GroceryListItem(
            name=n,
            quantities=[GroceryQuantity(quantity=1, unit="cup")],
            needed_for=["A"],
            importance="important",
            section="dairy",
            is_staple=False,
            verify_note=None,
        )
        for n in names
    ]
    return [GroceryListSection(section="dairy", items=items)]


def _on(saved: GroceryList) -> list[str]:
    return [i.name for s in saved.sections for i in s.items]


async def _delete_row(db: Database, name: str) -> None:
    await db.execute("DELETE FROM pantry WHERE name = ?", (name,))


async def _stocked_plan(db: Database, bought: ConfirmItem) -> int:
    first = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=db)
    saved, _result, _skipped = await stock_grocery_items(first.id, [bought], db, _SYN)
    assert "sour cream" not in _on(saved)
    return first.id


async def test_a_stocked_line_returns_when_the_pantry_row_that_answered_it_is_deleted(
    pantry_db: Database,
) -> None:
    await _stocked_plan(pantry_db, ConfirmItem(name="sour cream", quantity=1, unit="tub", category="auto"))

    held = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=pantry_db)
    assert "sour cream" not in _on(held) and held.plan is not None and held.plan.stocked == ["sour cream"]

    await _delete_row(pantry_db, "sour cream")
    back = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=pantry_db)

    assert "sour cream" in _on(back)
    assert back.plan is not None and back.plan.stocked == [] and back.plan.stocked_as == {}
    assert back.reconcile is not None and back.reconcile.added == ["sour cream"]


async def test_a_line_bought_as_something_else_stays_off_while_that_row_is_held_and_returns_when_it_goes(
    pantry_db: Database,
) -> None:
    await _stocked_plan(
        pantry_db,
        ConfirmItem(name="greek yogurt", grocery_line="sour cream", quantity=1, unit="tub", category="auto"),
    )

    held = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=pantry_db)
    assert held.plan is not None
    assert held.plan.stocked_as == {"sour cream": "greek yogurt"}
    assert "sour cream" not in _on(held)  # no row called sour cream, yet the line is answered

    await _delete_row(pantry_db, "greek yogurt")
    back = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=pantry_db)
    assert "sour cream" in _on(back) and back.plan is not None and back.plan.stocked == []


async def test_a_line_with_no_stocked_as_entry_is_answered_by_a_more_specific_row_of_its_own_kind(
    pantry_db: Database,
) -> None:
    """A line with no recorded answer is held by a row as the cook finds one: "dried yeast" for "yeast"."""
    first = await save_plan_grocery_list(_plan(), _sections("yeast", "onion"), pantry_db=pantry_db)
    await stock_grocery_items(
        first.id,
        [ConfirmItem(name="dried yeast", quantity=1, unit="packet", category="auto")],
        pantry_db,
        _SYN,
    )
    await mark_lines_bought(first.id, ["yeast"], pantry_db, _SYN)
    held = await save_plan_grocery_list(_plan(), _sections("yeast", "onion"), pantry_db=pantry_db)
    assert "yeast" not in _on(held) and held.plan is not None and held.plan.stocked == ["yeast"]


async def test_marking_a_line_bought_from_a_photo_follows_the_same_rule(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(_plan(), _sections("sour cream", "onion"), pantry_db=pantry_db)
    await stock_grocery_items(
        first.id, [ConfirmItem(name="sour cream", quantity=1, unit="tub", category="auto")], pantry_db, _SYN
    )
    # (stock_grocery_items already took the line; the photo path names a line that is still on a fresh list.)
    other = await save_plan_grocery_list(_plan("p2"), _sections("sour cream", "onion"), pantry_db=pantry_db)
    saved, bought, _missing = await mark_lines_bought(other.id, ["sour cream"], pantry_db, _SYN)
    assert bought == ["sour cream"] and saved.plan is not None and saved.plan.stocked_as == {}

    held = await save_plan_grocery_list(_plan("p2"), _sections("sour cream", "onion"), pantry_db=pantry_db)
    assert "sour cream" not in _on(held)  # the pantry holds sour cream
    await _delete_row(pantry_db, "sour cream")
    back = await save_plan_grocery_list(_plan("p2"), _sections("sour cream", "onion"), pantry_db=pantry_db)
    assert "sour cream" in _on(back)


async def test_adding_the_line_back_by_hand_clears_its_answer_and_another_plan_starts_clean(
    pantry_db: Database,
) -> None:
    await _stocked_plan(
        pantry_db,
        ConfirmItem(name="greek yogurt", grocery_line="sour cream", quantity=1, unit="tub", category="auto"),
    )
    again = await add_grocery_item("sour cream", None, None, pantry_db=pantry_db)
    assert again.plan is not None and again.plan.stocked == [] and again.plan.stocked_as == {}

    await _stocked_plan_again(pantry_db)
    replaced = await save_plan_grocery_list(_plan("other"), _sections("onion"), pantry_db=pantry_db)
    assert replaced.plan is not None and replaced.plan.stocked == [] and replaced.plan.stocked_as == {}


async def _stocked_plan_again(db: Database) -> None:
    first = await save_plan_grocery_list(_plan(), _sections("sour cream"), pantry_db=db)
    await stock_grocery_items(
        first.id, [ConfirmItem(name="leek", grocery_line="sour cream", quantity=1, category="auto")], db, _SYN
    )


async def test_a_list_read_names_the_stocked_lines_the_pantry_no_longer_holds(pantry_db: Database) -> None:
    await _stocked_plan(pantry_db, ConfirmItem(name="sour cream", quantity=1, unit="tub", category="auto"))
    held = await get_grocery_list(pantry_db=pantry_db)
    assert held is not None and held.stocked_released == []

    await _delete_row(pantry_db, "sour cream")
    gone = await get_grocery_list(pantry_db=pantry_db)
    assert gone is not None and gone.stocked_released == ["sour cream"]
    assert gone.plan is not None and gone.plan.stocked == ["sour cream"]  # reading never rewrites the plan
