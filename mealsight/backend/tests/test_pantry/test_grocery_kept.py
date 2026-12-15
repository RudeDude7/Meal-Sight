"""Keeping a recommendation: one at a time, sharing the list with a plan, and never dropped silently."""

from __future__ import annotations

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import (
    create_grocery_list,
    get_grocery_list,
    save_plan_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.grocery_kept import drop_kept, finish_kept, get_kept, keep_recommendation
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    KeptRecommendation,
    MissingIngredientInput,
    RecipeMissingIngredients,
)

_SYN: dict[str, str] = {}


def _line(name: str) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=1.0, unit=None)],
        needed_for=["Pierogi"],
        importance="important",
        section="pantry",
        is_staple=False,
        verify_note=None,
    )


def _sections(*names: str) -> list[GroceryListSection]:
    return [GroceryListSection(section="pantry", items=[_line(n) for n in names])]


def _info(session: str = "s1", name: str = "Pierogi", recipe: str = "r1") -> KeptRecommendation:
    return KeptRecommendation(session_id=session, recipe_id=recipe, recipe_name=name, servings=2)


def _names(lst: GroceryList | None) -> list[str]:
    assert lst is not None
    return [i.name for s in lst.sections for i in s.items]


def _item(lst: GroceryList, name: str) -> GroceryListItem:
    return next(i for s in lst.sections for i in s.items if i.name == name)


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5)


async def test_keeping_records_it_and_puts_its_items_on_a_list_made_for_the_purpose(
    pantry_db: Database,
) -> None:
    saved, kept = await keep_recommendation(_info(), _sections("flour", "sour cream"), pantry_db=pantry_db)

    assert kept.recipe_name == "Pierogi" and kept.item_names == ["flour", "sour cream"]
    assert sorted(_names(saved)) == ["flour", "sour cream"] and _item(saved, "flour").for_kept
    assert (await get_kept(pantry_db)) is not None


async def test_nothing_to_buy_means_nothing_to_keep(pantry_db: Database) -> None:
    with pytest.raises(PantryEditError) as caught:
        await keep_recommendation(_info(), [], pantry_db=pantry_db)
    assert caught.value.code == "invalid"


async def test_a_confirmed_plan_keeps_its_list_and_the_items_join_it(pantry_db: Database) -> None:
    plan_list = await save_plan_grocery_list(_plan(), _sections("leek"), pantry_db=pantry_db)

    saved, _kept = await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)

    assert (
        saved.id == plan_list.id and saved.plan is not None and saved.plan.plan_id == "p1"
    )  # still the plan's
    assert sorted(_names(saved)) == ["flour", "leek"]
    assert _item(saved, "flour").for_kept and not _item(saved, "leek").for_kept


async def test_the_kept_items_survive_the_plan_being_edited_or_replaced(pantry_db: Database) -> None:
    await save_plan_grocery_list(_plan("p1"), _sections("leek"), pantry_db=pantry_db)
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)

    edited = await save_plan_grocery_list(_plan("p1"), _sections("leek", "pear"), pantry_db=pantry_db)
    assert sorted(_names(edited)) == ["flour", "leek", "pear"]

    replaced = await save_plan_grocery_list(_plan("p2"), _sections("fig"), pantry_db=pantry_db)
    assert sorted(_names(replaced)) == ["fig", "flour"] and _item(replaced, "flour").for_kept
    assert await get_kept(pantry_db) is not None


async def test_a_later_recommendation_does_not_wipe_the_kept_items(pantry_db: Database) -> None:
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)
    recipe = RecipeMissingIngredients(
        recipe_id="2",
        recipe_name="Other",
        missing_ingredients=[
            MissingIngredientInput(name="garlic", quantity=1, unit=None, importance="critical")
        ],
    )

    made = await create_grocery_list([recipe], pantry_db=pantry_db, synonym_map=_SYN)

    assert sorted(_names(made)) == ["flour", "garlic"]


async def test_a_second_kept_recommendation_is_a_conflict_that_names_the_first(pantry_db: Database) -> None:
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)

    with pytest.raises(PantryEditError) as caught:
        await keep_recommendation(_info("s2", "Risotto", "r2"), _sections("rice"), pantry_db=pantry_db)

    assert (
        caught.value.code == "conflict"
        and "Pierogi" in caught.value.message
        and "Risotto" in caught.value.message
    )
    assert (await get_kept(pantry_db)).recipe_name == "Pierogi"  # type: ignore[union-attr]


async def test_replacing_takes_the_unbought_items_of_the_first_off_the_list_and_keeps_what_was_bought(
    pantry_db: Database,
) -> None:
    first, _ = await keep_recommendation(_info(), _sections("flour", "sour cream"), pantry_db=pantry_db)
    await set_grocery_item_checked(first.id, "flour", True, pantry_db=pantry_db, synonym_map=_SYN)

    saved, kept = await keep_recommendation(
        _info("s2", "Risotto", "r2"), _sections("rice"), replace=True, pantry_db=pantry_db
    )

    assert kept.recipe_name == "Risotto"
    assert sorted(_names(saved)) == ["flour", "rice"]  # sour cream (not bought) left; flour (ticked) stayed
    assert not _item(saved, "flour").for_kept and _item(saved, "rice").for_kept


async def test_keeping_the_same_one_again_just_refreshes_it(pantry_db: Database) -> None:
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)
    saved, kept = await keep_recommendation(_info(), _sections("flour", "sour cream"), pantry_db=pantry_db)
    assert kept.item_names == ["flour", "sour cream"] and sorted(_names(saved)) == ["flour", "sour cream"]


async def test_dropping_removes_only_what_nothing_was_bought_for(pantry_db: Database) -> None:
    first, _ = await keep_recommendation(_info(), _sections("flour", "sour cream"), pantry_db=pantry_db)
    await set_grocery_item_checked(first.id, "flour", True, pantry_db=pantry_db, synonym_map=_SYN)

    saved, gone = await drop_kept(pantry_db=pantry_db)

    assert [i.name for i in gone] == ["sour cream"]
    assert _names(saved) == ["flour"] and not _item(saved, "flour").for_kept
    assert await get_kept(pantry_db) is None


async def test_finishing_clears_the_commitment_and_leaves_the_lines(pantry_db: Database) -> None:
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)
    saved = await finish_kept(pantry_db)
    assert saved is not None and _names(saved) == ["flour"] and not _item(saved, "flour").for_kept
    assert await get_kept(pantry_db) is None
    assert (await get_grocery_list(pantry_db=pantry_db)) is not None
