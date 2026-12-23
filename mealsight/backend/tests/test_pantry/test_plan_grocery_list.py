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


# ---- a confirmed plan changes: what the user did to the list decides each line's fate ---------------


from mealsight.pantry.grocery import reconcile_plan_list  # noqa: E402


def _line(name: str, **flags: bool) -> GroceryListItem:
    return _item(name).model_copy(update=flags)


def _lines(list_: object) -> dict[str, GroceryListItem]:
    return {i.name: i for s in list_.sections for i in s.items}  # type: ignore[attr-defined]


def _secs(*items: GroceryListItem) -> list[GroceryListSection]:
    return [GroceryListSection(section="produce", items=list(items))]


def test_a_stocked_line_keeps_its_stocked_mark_while_the_plan_still_needs_it() -> None:
    old = _secs(_line("plum", checked=True, stocked=True))

    merged, summary = reconcile_plan_list(old, _sections("plum"))

    assert _lines(type("L", (), {"sections": merged}))["plum"].stocked is True
    assert summary.removed == [] and summary.in_pantry == []


def test_a_stocked_line_the_plan_no_longer_needs_leaves_the_list_and_the_pantry_is_not_touched() -> None:
    old = _secs(_line("plum", checked=True, stocked=True), _line("leek"))

    merged, summary = reconcile_plan_list(old, _sections("leek"))

    assert [i.name for s in merged for i in s.items] == ["leek"]
    assert summary.in_pantry == [
        "plum"
    ]  # a note for the page: it stays in the pantry, which this never writes
    assert summary.removed == []


def test_a_ticked_but_not_stocked_line_the_plan_no_longer_needs_stays_marked_as_bought() -> None:
    old = _secs(_line("pear", checked=True), _line("leek"))

    merged, summary = reconcile_plan_list(old, _sections("leek"))

    pear = {i.name: i for s in merged for i in s.items}["pear"]
    assert pear.checked and pear.dropped_from_plan and pear.needed_for == []
    assert summary.kept_bought == ["pear"] and summary.removed == []


def test_a_line_neither_bought_nor_needed_is_removed_and_counted() -> None:
    old = _secs(_line("fig"), _line("kiwi"), _line("leek"))

    merged, summary = reconcile_plan_list(old, _sections("leek"))

    assert [i.name for s in merged for i in s.items] == ["leek"]
    assert sorted(summary.removed) == ["fig", "kiwi"]


def test_a_newly_needed_line_is_added_and_marked_new_since_confirmation_and_stays_marked() -> None:
    merged, summary = reconcile_plan_list(_secs(_line("leek")), _sections("leek", "kiwi"))

    by_name = {i.name: i for s in merged for i in s.items}
    assert by_name["kiwi"].new_since_confirm and not by_name["leek"].new_since_confirm
    assert summary.added == ["kiwi"]
    again, second = reconcile_plan_list(merged, _sections("leek", "kiwi"))
    assert {i.name: i for s in again for i in s.items}["kiwi"].new_since_confirm
    assert second.added == []


def test_lines_the_user_added_by_hand_are_untouched_by_every_rule() -> None:
    old = _secs(
        _line("saffron", manual=True),
        _line("ticked hand", manual=True, checked=True),
        _line("pear", checked=True),
        _line("fig"),
    )

    merged, summary = reconcile_plan_list(old, _sections("leek"))

    names = {i.name for s in merged for i in s.items}
    assert {"saffron", "ticked hand"} <= names
    assert {i.name: i for s in merged for i in s.items}["ticked hand"].checked
    assert "saffron" not in summary.removed and "ticked hand" not in summary.kept_bought
    assert summary.removed == ["fig"] and summary.kept_bought == ["pear"]


def test_a_bought_line_the_plan_needs_again_is_an_ordinary_line_once_more() -> None:
    old = _secs(_line("pear", checked=True, dropped_from_plan=True, needed_for=[]))

    merged, _ = reconcile_plan_list(old, _sections("pear"))

    pear = {i.name: i for s in merged for i in s.items}["pear"]
    assert pear.checked and not pear.dropped_from_plan and pear.needed_for == ["A"]


async def test_saving_the_same_plan_again_reconciles_and_says_what_it_did(pantry_db: Database) -> None:
    saved = await save_plan_grocery_list(
        _plan(), _sections("leek", "pear", "plum", "fig"), pantry_db=pantry_db
    )
    for name in ("pear", "plum"):
        await set_grocery_item_checked(saved.id, name, True, pantry_db=pantry_db)

    updated = await save_plan_grocery_list(_plan(), _sections("leek", "kiwi"), pantry_db=pantry_db)

    assert updated.id == saved.id
    assert updated.reconcile is not None
    assert updated.reconcile.removed == ["fig"] and updated.reconcile.kept_bought == ["pear", "plum"]
    assert updated.reconcile.added == ["kiwi"]
    fetched = await get_grocery_list(pantry_db=pantry_db)
    assert fetched is not None and fetched.reconcile is None  # a summary of one update, not part of the list
    assert {i.name for s in fetched.sections for i in s.items} == {"leek", "kiwi", "pear", "plum"}


# ---- a ticked line the plan now needs more of ---------------------------------------------


from mealsight.pantry.grocery import quantity_increased  # noqa: E402


def _qty(quantity: float | None, unit: str | None = None) -> GroceryQuantity:
    return GroceryQuantity(quantity=quantity, unit=unit)


def _with_qty(name: str, quantity: float | None, unit: str | None = None, **flags: bool) -> GroceryListItem:
    return _item(name).model_copy(update={"quantities": [_qty(quantity, unit)], **flags})


def test_a_ticked_line_the_plan_now_needs_more_of_keeps_its_tick_and_is_marked() -> None:
    old = _secs(_with_qty("flour", 2, "cup", checked=True))
    new = _secs(_with_qty("flour", 4, "cup"))

    merged, summary = reconcile_plan_list(old, new)

    flour = {i.name: i for s in merged for i in s.items}["flour"]
    assert flour.checked and flour.quantity_increased
    assert flour.quantities[0].quantity == 4
    assert summary.increased == ["flour"]


def test_an_unticked_line_the_plan_needs_more_of_is_just_a_bigger_line() -> None:
    merged, summary = reconcile_plan_list(
        _secs(_with_qty("flour", 2, "cup")), _secs(_with_qty("flour", 4, "cup"))
    )

    flour = {i.name: i for s in merged for i in s.items}["flour"]
    assert not flour.checked and not flour.quantity_increased
    assert summary.increased == []


def test_a_ticked_line_the_plan_needs_less_of_is_not_marked() -> None:
    merged, summary = reconcile_plan_list(
        _secs(_with_qty("flour", 4, "cup", checked=True)), _secs(_with_qty("flour", 2, "cup"))
    )

    flour = {i.name: i for s in merged for i in s.items}["flour"]
    assert flour.checked and not flour.quantity_increased
    assert summary.increased == []


def test_the_marker_stays_through_later_updates_and_is_named_only_once() -> None:
    first, one = reconcile_plan_list(
        _secs(_with_qty("flour", 2, "cup", checked=True)), _secs(_with_qty("flour", 4, "cup"))
    )

    second, two = reconcile_plan_list(first, _secs(_with_qty("flour", 4, "cup")))

    assert {i.name: i for s in second for i in s.items}["flour"].quantity_increased
    assert one.increased == ["flour"] and two.increased == []


def test_quantity_increased_compares_unit_by_unit() -> None:
    assert quantity_increased([_qty(2, "cup")], [_qty(4, "cup")])
    assert not quantity_increased([_qty(4, "cup")], [_qty(2, "cup")])
    assert not quantity_increased([_qty(2, "cup")], [_qty(2, "CUP")])
    # a unit the line did not have before is more to buy; two units are never netted against each other
    assert quantity_increased([_qty(2, "cup")], [_qty(2, "cup"), _qty(1, "tbsp")])
    assert quantity_increased([_qty(2, "clove")], [_qty(1, "head")])
    # "some" before and an amount now counts; no amount now cannot be said to have grown
    assert quantity_increased([_qty(None)], [_qty(3)])
    assert not quantity_increased([_qty(3)], [_qty(None)])


async def test_ticking_or_unticking_a_marked_line_clears_the_marker(pantry_db: Database) -> None:
    saved = await save_plan_grocery_list(_plan(), _secs(_with_qty("leek", 2, "cup")), pantry_db=pantry_db)
    await set_grocery_item_checked(saved.id, "leek", True, pantry_db=pantry_db)
    await save_plan_grocery_list(_plan(), _secs(_with_qty("leek", 4, "cup")), pantry_db=pantry_db)
    marked = await get_grocery_list(pantry_db=pantry_db)
    assert marked is not None and _lines(marked)["leek"].quantity_increased

    await set_grocery_item_checked(
        saved.id, "leek", True, pantry_db=pantry_db
    )  # bought the rest, ticks again

    cleared = await get_grocery_list(pantry_db=pantry_db)
    assert cleared is not None and not _lines(cleared)["leek"].quantity_increased
    assert _lines(cleared)["leek"].checked
