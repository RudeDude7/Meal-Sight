"""Keeping a recommendation: one at a time, sharing the list with a plan, and never dropped silently."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import (
    create_grocery_list,
    get_grocery_list,
    save_plan_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.grocery_edit import add_grocery_item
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


def _line(name: str, recipe: str | None = "Pierogi", *, manual: bool = False) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=1.0, unit=None)],
        needed_for=[recipe] if recipe else [],
        manual=manual,
        importance="important",
        section="pantry",
        is_staple=False,
        verify_note=None,
    )


def _sections(*names: str, recipe: str = "Pierogi") -> list[GroceryListSection]:
    return [GroceryListSection(section="pantry", items=[_line(n, recipe) for n in names])]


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
        await keep_recommendation(
            _info("s2", "Risotto", "r2"), _sections("rice", recipe="Risotto"), pantry_db=pantry_db
        )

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
        _info("s2", "Risotto", "r2"), _sections("rice", recipe="Risotto"), replace=True, pantry_db=pantry_db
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


def _merged(
    recipe: str, own: list[str], *, manual: Sequence[str] = (), other_kept: Sequence[str] = ()
) -> list[GroceryListSection]:
    """The list a recommendation RETURNS: its own lines, then what carry_forward appended to it."""
    items = [_line(n, recipe) for n in own]
    items += [_line(n, None, manual=True) for n in manual]
    items += [_line(n, "Earlier Recipe").model_copy(update={"for_kept": True}) for n in other_kept]
    return [GroceryListSection(section="pantry", items=items)]


async def test_keeping_adopts_only_the_lines_made_for_the_recipe_not_what_the_user_typed(
    pantry_db: Database,
) -> None:
    """Found 2026-12-27: the returned list also carries hand-typed lines, which Keep adopted, so the card
    counted them as ingredients the recipe had ("2 of 5" with none of the recipe's own three in hand)."""
    for name in ("paper towel", "dish soap"):  # typed in by hand before the recommendation
        await add_grocery_item(name, pantry_db=pantry_db, synonym_map=_SYN)
    sections = _merged("Honey Teriyaki Salmon", ["salmon", "sake"], manual=["paper towel", "dish soap"])

    saved, kept = await keep_recommendation(
        _info(name="Honey Teriyaki Salmon"), sections, pantry_db=pantry_db
    )

    assert kept.item_names == ["salmon", "sake"]
    assert _item(saved, "salmon").for_kept and _item(saved, "sake").for_kept
    assert not _item(saved, "paper towel").for_kept and not _item(saved, "dish soap").for_kept
    assert _item(saved, "paper towel").manual and _item(saved, "dish soap").manual


async def test_a_recommendation_does_not_adopt_the_lines_of_one_already_kept(pantry_db: Database) -> None:
    await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)

    _saved, kept = await keep_recommendation(
        _info("s2", "Risotto", "r2"),
        _merged("Risotto", ["rice"], other_kept=["flour"]),
        replace=True,
        pantry_db=pantry_db,
    )

    assert kept.item_names == ["rice"]


async def test_a_hand_typed_line_the_recipe_also_needs_is_the_recipes_and_still_survives_a_drop(
    pantry_db: Database,
) -> None:
    await add_grocery_item("sake", pantry_db=pantry_db, synonym_map=_SYN)
    await add_grocery_item("paper towel", pantry_db=pantry_db, synonym_map=_SYN)
    sections = [
        GroceryListSection(
            section="pantry",
            items=[_line("sake", "Pierogi", manual=True), _line("paper towel", None, manual=True)],
        )
    ]

    _saved, kept = await keep_recommendation(_info(), sections, pantry_db=pantry_db)
    after, _gone = await drop_kept(pantry_db=pantry_db)

    assert kept.item_names == ["sake"]
    assert sorted(_names(after)) == ["paper towel", "sake"]  # nothing the user typed is deleted
    assert not _item(after, "sake").for_kept


async def test_dropping_never_deletes_a_manual_line_even_one_wrongly_tagged_by_an_older_keep(
    pantry_db: Database,
) -> None:
    saved, _ = await keep_recommendation(_info(), _sections("flour"), pantry_db=pantry_db)
    tagged = _item(saved, "flour").model_copy(update={"manual": True})
    from mealsight.pantry.grocery_edit import _all_items, _write

    await _write(pantry_db, saved, [tagged, *[i for i in _all_items(saved) if i.name != "flour"]], saved.plan)

    after, gone = await drop_kept(pantry_db=pantry_db)

    assert _names(after) == ["flour"] and gone == []


async def test_the_recipe_name_is_matched_ignoring_case_and_stray_spaces(pantry_db: Database) -> None:
    """The corpus has names like "Chakchouka " with a trailing space."""
    _saved, kept = await keep_recommendation(
        _info(name="Chakchouka "), _sections("eggs", recipe="Chakchouka"), pantry_db=pantry_db
    )
    assert kept.item_names == ["eggs"]


async def test_a_list_with_no_line_made_for_the_recipe_is_nothing_to_keep(pantry_db: Database) -> None:
    only_manual = _merged("Pierogi", [], manual=["paper towel"])
    with pytest.raises(PantryEditError) as caught:
        await keep_recommendation(_info(), only_manual, pantry_db=pantry_db)
    assert caught.value.code == "invalid"
