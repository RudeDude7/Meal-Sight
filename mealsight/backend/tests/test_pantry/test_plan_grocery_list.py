"""A confirmed meal plan's shopping list as THE active grocery list."""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.pantry.grocery import (
    create_grocery_list,
    get_grocery_list,
    save_plan_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.models import (
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    MissingIngredientInput,
    RecipeMissingIngredients,
)


def _item(name: str) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=1.0, unit=None)],
        needed_for=["A"],
        importance="important",
        section="produce",
        is_staple=False,
        verify_note=None,
    )


def _sections(*names: str) -> list[GroceryListSection]:
    return [GroceryListSection(section="produce", items=[_item(n) for n in names])]


def _plan(plan_id: str = "p1", days: int = 5) -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=days, recipes=["A", "B"]
    )


def _names(list_: object) -> list[str]:
    return [i.name for s in list_.sections for i in s.items]  # type: ignore[attr-defined]


def _ticked(list_: object) -> set[str]:
    return {i.name for s in list_.sections for i in s.items if i.checked}  # type: ignore[attr-defined]


async def test_confirming_makes_the_plan_list_the_active_list(pantry_db: Database) -> None:
    saved = await save_plan_grocery_list(_plan(), _sections("leek", "pear"), pantry_db=pantry_db)

    active = await get_grocery_list(pantry_db=pantry_db)
    assert active is not None and active.id == saved.id
    assert active.plan is not None and active.plan.plan_id == "p1"
    assert _names(active) == ["leek", "pear"]


async def test_names_ticked_before_confirming_start_ticked(pantry_db: Database) -> None:
    saved = await save_plan_grocery_list(
        _plan(), _sections("leek", "pear"), checked_names=["pear", "not on the list"], pantry_db=pantry_db
    )
    assert _ticked(saved) == {"pear"}


async def test_editing_the_same_plan_updates_in_place_and_keeps_ticks_on_surviving_items(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan(), _sections("leek", "pear", "fig"), pantry_db=pantry_db)
    await set_grocery_item_checked(first.id, "leek", True, pantry_db=pantry_db)
    await set_grocery_item_checked(first.id, "pear", True, pantry_db=pantry_db)

    # An edit drops fig, keeps leek and pear, adds plum. A tick the user made on the Grocery page survives.
    second = await save_plan_grocery_list(_plan(), _sections("leek", "pear", "plum"), pantry_db=pantry_db)

    assert second.id == first.id
    assert _names(second) == ["leek", "pear", "plum"]
    assert _ticked(second) == {"leek", "pear"}


async def test_an_item_unticked_on_the_grocery_page_stays_unticked_after_an_edit(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(
        _plan(), _sections("leek"), checked_names=["leek"], pantry_db=pantry_db
    )
    await set_grocery_item_checked(first.id, "leek", False, pantry_db=pantry_db)

    second = await save_plan_grocery_list(
        _plan(), _sections("leek"), checked_names=["leek"], pantry_db=pantry_db
    )
    assert _ticked(second) == set()


async def test_a_different_plan_replaces_the_list_and_keeps_the_old_one_as_replaced(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan("p1"), _sections("leek"), pantry_db=pantry_db)
    second = await save_plan_grocery_list(_plan("p2"), _sections("pear"), pantry_db=pantry_db)

    assert second.id != first.id
    active = await get_grocery_list(pantry_db=pantry_db)
    assert active is not None and active.plan is not None and active.plan.plan_id == "p2"
    old = await get_grocery_list(list_id=first.id, pantry_db=pantry_db)
    assert old is not None and old.status == "replaced" and _names(old) == ["leek"]


async def test_a_recommendations_list_does_not_take_a_confirmed_plans_place(pantry_db: Database) -> None:
    plan_list = await save_plan_grocery_list(_plan(), _sections("leek"), pantry_db=pantry_db)

    recipe = RecipeMissingIngredients(
        recipe_id="1",
        recipe_name="R",
        missing_ingredients=[
            MissingIngredientInput(name="garlic", quantity=1, unit=None, importance="critical")
        ],
    )
    made = await create_grocery_list([recipe], pantry_db=pantry_db, synonym_map={})

    assert made.status == "recommendation"
    active = await get_grocery_list(pantry_db=pantry_db)
    assert active is not None and active.id == plan_list.id


async def test_a_recommendation_still_becomes_active_when_no_plan_is_confirmed(pantry_db: Database) -> None:
    recipe = RecipeMissingIngredients(
        recipe_id="1",
        recipe_name="R",
        missing_ingredients=[
            MissingIngredientInput(name="garlic", quantity=1, unit=None, importance="critical")
        ],
    )
    made = await create_grocery_list([recipe], pantry_db=pantry_db, synonym_map={})
    active = await get_grocery_list(pantry_db=pantry_db)
    assert made.status == "active" and active is not None and active.id == made.id and active.plan is None


async def test_a_tick_is_saved_with_the_list_and_keeps_the_plan_info(pantry_db: Database) -> None:
    saved = await save_plan_grocery_list(_plan(), _sections("leek"), pantry_db=pantry_db)
    after = await set_grocery_item_checked(saved.id, "leek", True, pantry_db=pantry_db)
    assert after is not None and after.plan is not None
    reread = await get_grocery_list(list_id=saved.id, pantry_db=pantry_db)
    assert reread is not None and _ticked(reread) == {"leek"}


async def test_two_ticks_at_once_both_survive(pantry_db: Database) -> None:
    import asyncio

    saved = await save_plan_grocery_list(_plan(), _sections("leek", "pear", "fig"), pantry_db=pantry_db)
    await asyncio.gather(
        set_grocery_item_checked(saved.id, "leek", True, pantry_db=pantry_db),
        set_grocery_item_checked(saved.id, "pear", True, pantry_db=pantry_db),
        set_grocery_item_checked(saved.id, "fig", True, pantry_db=pantry_db),
    )
    reread = await get_grocery_list(list_id=saved.id, pantry_db=pantry_db)
    assert reread is not None and _ticked(reread) == {"leek", "pear", "fig"}
