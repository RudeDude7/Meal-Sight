"""Adding, editing, removing and restoring grocery lines by hand, and what a plan does to them."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import (
    get_grocery_list,
    save_plan_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.grocery_edit import (
    add_grocery_item,
    edit_grocery_item,
    remove_grocery_items,
    restore_grocery_items,
)
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
)

_SYN: dict[str, str] = {}


async def _shelf(db: Database) -> None:
    for name, category in [
        ("milk", "dairy"),
        ("carrot", "vegetable"),
        ("chicken", "protein"),
        ("rice", "grain"),
    ]:
        await db.execute(
            "INSERT INTO shelf_life_reference (item_name, category) VALUES (?, ?)", (name, category)
        )


def _by_section(lst: GroceryList) -> dict[str, list[str]]:
    return {s.section: [i.name for i in s.items] for s in lst.sections}


def _names(lst: GroceryList) -> list[str]:
    return [i.name for s in lst.sections for i in s.items]


def _item(lst: GroceryList, name: str) -> GroceryListItem:
    return next(i for s in lst.sections for i in s.items if i.name == name)


def _generated(name: str, section: Any = "produce") -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=1.0, unit=None)],
        needed_for=["A"],
        importance="important",
        section=section,
        is_staple=False,
        verify_note=None,
    )


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5)


async def _plan_list(db: Database, plan_id: str = "p1", *names: str) -> GroceryList:
    sections = [
        GroceryListSection(section="produce", items=[_generated(n) for n in names or ("leek", "pear")])
    ]
    return await save_plan_grocery_list(_plan(plan_id), sections, pantry_db=db)


# ---- add ----------------------------------------


async def test_a_hand_added_item_goes_in_its_own_section_and_is_marked_manual(pantry_db: Database) -> None:
    await _shelf(pantry_db)
    await add_grocery_item("milk", 2, "l", pantry_db=pantry_db, synonym_map=_SYN)
    await add_grocery_item("carrot", pantry_db=pantry_db, synonym_map=_SYN)
    lst = await add_grocery_item("chicken", 500, "g", pantry_db=pantry_db, synonym_map=_SYN)

    assert _by_section(lst) == {"produce": ["carrot"], "protein": ["chicken"], "dairy": ["milk"]}
    milk = _item(lst, "milk")
    assert milk.manual and milk.quantity_text == "2 l milk" and not milk.is_staple
    assert _item(lst, "carrot").quantities == [] and _item(lst, "carrot").quantity_text is None


async def test_adding_starts_a_list_when_there_is_none(pantry_db: Database) -> None:
    assert await get_grocery_list(pantry_db=pantry_db) is None
    lst = await add_grocery_item("rice", pantry_db=pantry_db, synonym_map=_SYN)
    active = await get_grocery_list(pantry_db=pantry_db)
    assert active is not None and active.id == lst.id and _names(active) == ["rice"] and active.plan is None


async def test_a_name_already_on_the_list_is_a_conflict_not_a_second_line(pantry_db: Database) -> None:
    await add_grocery_item("milk", pantry_db=pantry_db, synonym_map=_SYN)
    with pytest.raises(PantryEditError) as caught:
        await add_grocery_item("Milk", pantry_db=pantry_db, synonym_map=_SYN)
    assert caught.value.code == "conflict"


@pytest.mark.parametrize(
    ("name", "quantity", "unit", "parameter"),
    [
        ("", 1, None, "name"),
        ("   ", 1, None, "name"),
        ("milk", 0, "l", "quantity"),
        ("milk", -1, None, "quantity"),
    ],
)
async def test_bad_input_is_refused_with_the_field(
    pantry_db: Database, name: str, quantity: float, unit: str | None, parameter: str
) -> None:
    with pytest.raises(PantryEditError) as caught:
        await add_grocery_item(name, quantity, unit, pantry_db=pantry_db, synonym_map=_SYN)
    assert caught.value.code == "invalid" and caught.value.parameter == parameter


# ---- edit ----------------------------------------


async def test_editing_a_quantity_rewords_the_line_and_makes_it_the_users_own(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)

    lst = await edit_grocery_item(plan_list.id, "leek", {"quantity": 3, "unit": "g"}, pantry_db, _SYN)

    leek = _item(lst, "leek")
    assert leek.quantity_text == "3 g leek" and leek.manual
    assert leek.needed_for == ["A"]  # its reasons are kept


async def test_a_rename_moves_the_line_to_the_right_aisle_and_a_clash_is_refused(pantry_db: Database) -> None:
    await _shelf(pantry_db)
    plan_list = await _plan_list(pantry_db, "p1", "leek", "carrot")

    lst = await edit_grocery_item(plan_list.id, "leek", {"name": "chicken"}, pantry_db, _SYN)
    assert _by_section(lst) == {"produce": ["carrot"], "protein": ["chicken"]}

    with pytest.raises(PantryEditError) as caught:
        await edit_grocery_item(plan_list.id, "chicken", {"name": "carrot"}, pantry_db, _SYN)
    assert caught.value.code == "conflict"


async def test_null_clears_a_field_and_an_unknown_item_is_not_found(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)
    lst = await edit_grocery_item(plan_list.id, "leek", {"quantity": None, "unit": None}, pantry_db, _SYN)
    assert _item(lst, "leek").quantities == []

    with pytest.raises(PantryEditError) as caught:
        await edit_grocery_item(plan_list.id, "ghost", {"quantity": 1}, pantry_db, _SYN)
    assert caught.value.code == "not_found"
    with pytest.raises(PantryEditError):
        await edit_grocery_item(plan_list.id, "leek", {"color": "red"}, pantry_db, _SYN)


async def test_an_edit_keeps_the_tick(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)
    await set_grocery_item_checked(plan_list.id, "leek", True, pantry_db=pantry_db, synonym_map=_SYN)
    lst = await edit_grocery_item(plan_list.id, "leek", {"quantity": 2}, pantry_db, _SYN)
    assert _item(lst, "leek").checked


# ---- remove and restore ----------------------------------------


async def test_remove_then_restore_puts_the_line_back_exactly(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)
    await set_grocery_item_checked(plan_list.id, "leek", True, pantry_db=pantry_db, synonym_map=_SYN)

    lst, removed = await remove_grocery_items(plan_list.id, ["leek"], pantry_db=pantry_db, synonym_map=_SYN)
    assert _names(lst) == ["pear"] and [i.name for i in removed] == ["leek"] and removed[0].checked

    back = await restore_grocery_items(plan_list.id, removed, pantry_db=pantry_db)
    assert _names(back) == ["leek", "pear"] and _item(back, "leek").checked


async def test_clear_completed_removes_exactly_the_ticked_lines(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db, "p1", "leek", "pear", "fig")
    for name in ("leek", "fig"):
        await set_grocery_item_checked(plan_list.id, name, True, pantry_db=pantry_db, synonym_map=_SYN)

    lst, removed = await remove_grocery_items(plan_list.id, None, True, pantry_db, _SYN)

    assert _names(lst) == ["pear"] and sorted(i.name for i in removed) == ["fig", "leek"]


async def test_removing_nothing_in_particular_is_refused(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)
    with pytest.raises(PantryEditError):
        await remove_grocery_items(plan_list.id, None, False, pantry_db, _SYN)


async def test_restoring_something_already_back_adds_no_duplicate(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db)
    _lst, removed = await remove_grocery_items(plan_list.id, ["leek"], pantry_db=pantry_db, synonym_map=_SYN)
    await restore_grocery_items(plan_list.id, removed, pantry_db=pantry_db)
    again = await restore_grocery_items(plan_list.id, removed, pantry_db=pantry_db)
    assert _names(again).count("leek") == 1


# ---- what a plan does to the user's lines ----------------------------------------


async def test_manual_lines_survive_a_plan_replacing_the_list(pantry_db: Database) -> None:
    await _plan_list(pantry_db, "p1", "leek")
    await add_grocery_item("milk", 2, "l", pantry_db=pantry_db, synonym_map=_SYN)

    second = await _plan_list(pantry_db, "p2", "pear")

    assert sorted(_names(second)) == ["milk", "pear"] and _item(second, "milk").manual


async def test_manual_lines_edits_and_removals_survive_the_same_plan_being_edited(
    pantry_db: Database,
) -> None:
    plan_list = await _plan_list(pantry_db, "p1", "leek", "pear", "fig")
    await add_grocery_item("milk", pantry_db=pantry_db, synonym_map=_SYN)
    await edit_grocery_item(plan_list.id, "leek", {"quantity": 5, "unit": "g"}, pantry_db, _SYN)
    await remove_grocery_items(plan_list.id, ["pear"], pantry_db=pantry_db, synonym_map=_SYN)

    # The plan is edited: it still needs leek, pear and fig, and now plum.
    edited = await _plan_list(pantry_db, "p1", "leek", "pear", "fig", "plum")

    assert sorted(_names(edited)) == ["fig", "leek", "milk", "plum"]  # pear stays off, milk stays
    assert _item(edited, "leek").quantity_text == "5 g leek"  # the user's wording wins


async def test_restoring_a_removed_plan_line_lets_the_plan_keep_it(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db, "p1", "leek", "pear")
    _lst, removed = await remove_grocery_items(plan_list.id, ["pear"], pantry_db=pantry_db, synonym_map=_SYN)
    await restore_grocery_items(plan_list.id, removed, pantry_db=pantry_db)

    edited = await _plan_list(pantry_db, "p1", "leek", "pear")
    assert sorted(_names(edited)) == ["leek", "pear"]


# ---- write serialization ----------------------------------------


async def test_concurrent_writes_of_every_kind_all_land(pantry_db: Database) -> None:
    plan_list = await _plan_list(pantry_db, "p1", "leek", "pear", "fig", "plum")

    await asyncio.gather(
        add_grocery_item("milk", pantry_db=pantry_db, synonym_map=_SYN),
        add_grocery_item("rice", pantry_db=pantry_db, synonym_map=_SYN),
        set_grocery_item_checked(plan_list.id, "leek", True, pantry_db=pantry_db, synonym_map=_SYN),
        edit_grocery_item(plan_list.id, "pear", {"quantity": 2}, pantry_db, _SYN),
        remove_grocery_items(plan_list.id, ["fig"], pantry_db=pantry_db, synonym_map=_SYN),
    )

    final = await get_grocery_list(pantry_db=pantry_db)
    assert final is not None
    assert sorted(_names(final)) == ["leek", "milk", "pear", "plum", "rice"]
    assert _item(final, "leek").checked and _item(final, "pear").manual


async def test_editing_the_quantity_and_unit_leaves_the_name_alone_and_keeps_them_in_their_own_fields(
    pantry_db: Database,
) -> None:
    first = await add_grocery_item("avocado", pantry_db=pantry_db, synonym_map=_SYN)

    edited = await edit_grocery_item(
        first.id, "avocado", {"quantity": 5, "unit": "units"}, pantry_db=pantry_db, synonym_map=_SYN
    )

    (line,) = [i for s in edited.sections for i in s.items]
    assert line.name == "avocado"
    assert [(q.quantity, q.unit) for q in line.quantities] == [(5.0, "units")]
    assert line.amount_text == "5 units"  # the page shows this beside the name, not inside it
    assert line.quantity_text == "5 units avocado"  # the whole line, for copying and exporting


async def test_a_typed_fractional_count_is_shown_as_typed_not_rounded(pantry_db: Database) -> None:
    # A tomato, which the cook divides; an egg is refused (tests/test_pantry/test_whole_only.py).
    first = await add_grocery_item("tomato", 2.5, None, pantry_db=pantry_db, synonym_map=_SYN)

    (line,) = [i for s in first.sections for i in s.items]
    assert line.amount_text == "2.5" and line.quantities[0].quantity == 2.5


def test_a_manual_grocery_line_quantity_is_bounded_like_the_pantry() -> None:
    from mealsight.pantry.grocery_edit import _clean_amount

    with pytest.raises(PantryEditError) as caught:
        _clean_amount(1e308, None)
    assert "at most 100,000" in caught.value.message
    assert _clean_amount(100_000, "g")[0] == 100_000
