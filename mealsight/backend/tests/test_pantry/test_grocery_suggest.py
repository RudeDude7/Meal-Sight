"""Suggestions for the grocery list, and adding bought lines to the pantry."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

from mealsight.db.connection import Database
from mealsight.pantry.amounts import LOW_FULLNESS
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.grocery import get_grocery_list, save_plan_grocery_list, set_grocery_item_checked
from mealsight.pantry.grocery_edit import add_grocery_item, remove_grocery_items
from mealsight.pantry.grocery_suggest import (
    dismiss_suggestions,
    grocery_suggestions,
    mark_lines_bought,
    match_list_lines,
    stock_grocery_items,
)
from mealsight.pantry.models import GroceryListItem, GroceryListSection, GroceryPlanInfo, GroceryQuantity
from mealsight.pantry.query import get_pantry

TODAY = date(2026, 12, 14)
_SYN: dict[str, str] = {}


async def _stock(db: Database, name: str, **kw: Any) -> None:
    await confirm_items([ConfirmItem(name=name, **kw)], pantry_db=db, synonym_map=_SYN)


async def _set_left(db: Database, name: str, left: float) -> None:
    await db.execute("UPDATE pantry SET remaining_amount = ? WHERE name = ?", (left, name))


async def _expire_in(db: Database, name: str, days: int) -> None:
    """Makes the item expire `days` from TODAY by moving its added date (the shelf life stays as it was)."""
    row = await db.fetch_one("SELECT estimated_shelf_days FROM pantry WHERE name = ?", (name,))
    assert row is not None and row["estimated_shelf_days"] is not None
    added = TODAY - timedelta(days=row["estimated_shelf_days"] - days)
    await db.execute(
        "UPDATE pantry SET added_date = ? WHERE name = ?", (added.isoformat() + " 00:00:00", name)
    )


async def _names(db: Database) -> dict[str, list[str]]:
    found = await grocery_suggestions(pantry_db=db, today=TODAY)
    return {s.name: [r.kind for r in s.reasons] for s in found}


async def _jar(db: Database, name: str, size: float, left: float, unit: str = "g") -> None:
    await _stock(db, name, quantity=1, package_amount=size, package_amount_unit=unit, category="condiment")
    await _set_left(db, name, left)


# ---- running low ----------------------------------------


async def test_a_container_at_or_under_the_bars_red_level_is_suggested_and_a_fuller_one_is_not(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db, "cumin", 100, 100 * LOW_FULLNESS - 1)
    await _jar(pantry_db, "paprika", 100, 100 * LOW_FULLNESS + 5)

    found = await grocery_suggestions(pantry_db=pantry_db, today=TODAY)

    assert [s.name for s in found] == ["cumin"]
    assert found[0].reasons[0].text == "running low: 14% left (14 g of 100 g)"


async def test_an_item_with_no_container_amount_is_never_called_low(pantry_db: Database) -> None:
    await _stock(pantry_db, "egg", quantity=1, unit="count", category="protein")
    assert "low" not in (await _names(pantry_db)).get("egg", [])


# ---- expiring ----------------------------------------


async def test_expired_and_expiring_items_are_suggested_with_the_reason(pantry_db: Database) -> None:
    await _stock(pantry_db, "milk", quantity=1, unit="carton", category="dairy")
    await _stock(pantry_db, "spinach", quantity=1, unit="bag", category="vegetable")
    await _stock(pantry_db, "rice", quantity=1, unit="bag", category="grain")
    await _expire_in(pantry_db, "milk", -2)
    await _expire_in(pantry_db, "spinach", 1)
    await _expire_in(pantry_db, "rice", 60)

    found = {s.name: s.reasons[0] for s in await grocery_suggestions(pantry_db=pantry_db, today=TODAY)}

    assert set(found) == {"milk", "spinach"}
    assert found["milk"].kind == "expired" and found["milk"].text == "past its date by 2 days"
    assert found["spinach"].kind == "expiring" and found["spinach"].text == "expires in 1 day"


async def test_an_item_that_is_both_low_and_expiring_is_one_suggestion_with_both_reasons(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db, "cream", 250, 20, "ml")
    await _expire_in(pantry_db, "cream", 1)

    found = await grocery_suggestions(pantry_db=pantry_db, today=TODAY)

    assert [s.name for s in found] == ["cream"]  # offered once, not once per signal
    assert [r.kind for r in found[0].reasons] == ["low", "expiring"]


async def test_an_item_whose_name_vision_was_unsure_of_is_not_suggested(pantry_db: Database) -> None:
    await _stock(pantry_db, "meat likely pork", quantity=1, unit="package", category="protein")
    await _expire_in(pantry_db, "meat likely pork", 1)
    assert await _names(pantry_db) == {}


# ---- not offering what is already handled ----------------------------------------


async def test_an_item_already_on_the_list_is_not_suggested_ticked_or_not(pantry_db: Database) -> None:
    await _jar(pantry_db, "cumin", 100, 5)
    await _jar(pantry_db, "paprika", 100, 5)
    first = await add_grocery_item("cumin", pantry_db=pantry_db, synonym_map=_SYN)
    await add_grocery_item("paprika", pantry_db=pantry_db, synonym_map=_SYN)
    await set_grocery_item_checked(first.id, "paprika", True, pantry_db=pantry_db, synonym_map=_SYN)

    assert await _names(pantry_db) == {}

    # Taken off the list again, it is NOT straight back as a suggestion: removing it said "not now".
    await remove_grocery_items(first.id, ["cumin"], pantry_db=pantry_db, synonym_map=_SYN)
    assert await _names(pantry_db) == {}


async def test_a_dismissed_suggestion_stays_dismissed_while_it_still_qualifies(pantry_db: Database) -> None:
    await _jar(pantry_db, "cumin", 100, 5)
    assert await dismiss_suggestions(["cumin"], pantry_db=pantry_db, synonym_map=_SYN) == 1

    for _ in range(3):  # however often the page asks
        assert await _names(pantry_db) == {}
    await _set_left(pantry_db, "cumin", 3)  # cooked with some more: still low, still declined
    assert await _names(pantry_db) == {}


async def test_a_dismissal_is_dropped_once_the_item_stops_qualifying_so_it_can_be_offered_again(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db, "cumin", 100, 5)
    await dismiss_suggestions(["cumin"], pantry_db=pantry_db, synonym_map=_SYN)
    assert await _names(pantry_db) == {}

    await _set_left(pantry_db, "cumin", 100)  # bought a new jar
    assert await _names(pantry_db) == {}
    assert await pantry_db.fetch_all("SELECT name FROM grocery_dismissed") == []

    await _set_left(pantry_db, "cumin", 8)  # and it runs low again, later
    assert list(await _names(pantry_db)) == ["cumin"]


# ---- stocking the pantry from the list ----------------------------------------


def _line(name: str, quantity: float | None = None, unit: str | None = None) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=quantity, unit=unit)] if quantity else [],
        needed_for=[],
        importance="important",
        section="pantry",
        is_staple=False,
        verify_note=None,
    )


async def _list(db: Database, *lines: GroceryListItem) -> int:
    plan = GroceryPlanInfo(plan_id="p", start_date="2026-12-14", end_date="2026-12-18", day_count=5)
    saved = await save_plan_grocery_list(
        plan, [GroceryListSection(section="pantry", items=list(lines))], pantry_db=db
    )
    return saved.id


async def test_a_bought_line_becomes_a_pantry_row_and_leaves_the_list(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("lentil", 500, "g"))

    saved, result, skipped = await stock_grocery_items(
        list_id, [ConfirmItem(name="lentil", quantity=500, unit="g", category="auto")], pantry_db, _SYN
    )

    assert result.added_count == 1 and skipped == []
    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "lentil")
    assert (row.quantity, row.unit) == (500, "g")
    assert [i.name for s in saved.sections for i in s.items] == []  # in the pantry, so off the list


async def test_what_is_bought_is_added_to_what_the_pantry_already_has(pantry_db: Database) -> None:
    await _stock(pantry_db, "rice", quantity=2, unit="bag", category="grain")
    list_id = await _list(pantry_db, _line("rice", 3, "bag"))

    _saved, result, _skipped = await stock_grocery_items(
        list_id, [ConfirmItem(name="rice", quantity=3, unit="bag", category="auto")], pantry_db, _SYN
    )

    assert result.increased_count == 1
    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "rice")
    assert row.quantity == 5


async def test_a_unit_that_does_not_match_is_refused_for_that_item_alone_and_never_converted(
    pantry_db: Database,
) -> None:
    await _stock(pantry_db, "rice", quantity=2, unit="bag", category="grain")
    list_id = await _list(pantry_db, _line("rice", 500, "g"), _line("lentil", 200, "g"))

    saved, result, _skipped = await stock_grocery_items(
        list_id,
        [
            ConfirmItem(name="rice", quantity=500, unit="g", category="auto"),
            ConfirmItem(name="lentil", quantity=200, unit="g", category="auto"),
        ],
        pantry_db,
        _SYN,
    )

    by_name = {o.name: o for o in result.outcomes}
    assert by_name["rice"].status == "failed" and "counts rice in bag and this is g" in (
        by_name["rice"].error or ""
    )
    assert by_name["lentil"].status == "added"  # the other item was still written
    rice = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "rice")
    assert (rice.quantity, rice.unit) == (2, "bag")  # untouched
    assert [i.name for s in saved.sections for i in s.items] == ["rice"]  # the refused line is still offered


async def test_the_user_can_replace_instead_when_the_units_differ(pantry_db: Database) -> None:
    await _stock(pantry_db, "rice", quantity=2, unit="bag", category="grain")
    list_id = await _list(pantry_db, _line("rice", 500, "g"))

    _saved, result, _skipped = await stock_grocery_items(
        list_id,
        [ConfirmItem(name="rice", quantity=500, unit="g", category="auto", mode="replace")],
        pantry_db,
        _SYN,
    )

    assert result.replaced_count == 1
    rice = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "rice")
    assert (rice.quantity, rice.unit) == (500, "g")


async def test_a_line_already_stocked_is_skipped_not_added_twice(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("lentil", 500, "g"))
    item = ConfirmItem(name="lentil", quantity=500, unit="g", category="auto")
    await stock_grocery_items(list_id, [item], pantry_db, _SYN)

    _saved, result, skipped = await stock_grocery_items(list_id, [item], pantry_db, _SYN)

    assert skipped == ["lentil"] and result.outcomes == []
    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "lentil")
    assert row.quantity == 500


async def test_two_clicks_at_once_add_it_once(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("lentil", 500, "g"))
    item = ConfirmItem(name="lentil", quantity=500, unit="g", category="auto")

    await asyncio.gather(*[stock_grocery_items(list_id, [item], pantry_db, _SYN) for _ in range(4)])

    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "lentil")
    assert row.quantity == 500
    final = await get_grocery_list(pantry_db=pantry_db)
    assert final is not None and final.plan is not None


# ---- removing a suggested line is "not now" ---------------------------------------------


async def test_removing_a_line_dismisses_its_suggestion_while_it_still_qualifies_then_lets_it_return(
    pantry_db: Database,
) -> None:
    await _jar(pantry_db, "cumin", 100, 5)
    assert list(await _names(pantry_db)) == ["cumin"]
    lst = await add_grocery_item("cumin", pantry_db=pantry_db, synonym_map=_SYN)
    assert await _names(pantry_db) == {}  # on the list, so not offered

    await remove_grocery_items(lst.id, ["cumin"], pantry_db=pantry_db, synonym_map=_SYN)

    for _ in range(3):  # however often the page asks, and cooked down a little more
        assert await _names(pantry_db) == {}
    await _set_left(pantry_db, "cumin", 3)
    assert await _names(pantry_db) == {}
    await _set_left(pantry_db, "cumin", 90)  # restocked: it stops qualifying, and the dismissal is dropped
    assert await _names(pantry_db) == {}
    await _set_left(pantry_db, "cumin", 4)  # low again, later: offered again
    assert list(await _names(pantry_db)) == ["cumin"]


async def test_removing_a_line_that_was_never_suggested_leaves_no_lasting_dismissal(
    pantry_db: Database,
) -> None:
    lst = await add_grocery_item("saffron", pantry_db=pantry_db, synonym_map=_SYN)

    await remove_grocery_items(lst.id, ["saffron"], pantry_db=pantry_db, synonym_map=_SYN)
    await _names(pantry_db)  # reading the suggestions drops a dismissal nothing qualifies for

    rows = await pantry_db.fetch_all("SELECT name FROM grocery_dismissed")
    assert [r["name"] for r in rows] == []


# ---- stocking takes the line off the list, and a plan edit does not bring it back --------------------------


def _plan_info(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5, recipes=["A"]
    )


def _plan_sections(*names: str) -> list[GroceryListSection]:
    return [GroceryListSection(section="produce", items=[_line(n, 1, None) for n in names])]


def _names_on(list_: Any) -> list[str]:
    return [i.name for s in list_.sections for i in s.items]


async def test_stocking_two_lines_puts_both_in_the_pantry_and_takes_both_off_the_list(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(
        _plan_info(), _plan_sections("leek", "pear", "plum"), pantry_db=pantry_db
    )

    saved, result, skipped = await stock_grocery_items(
        first.id,
        [
            ConfirmItem(name="leek", quantity=1, unit=None, category="auto"),
            ConfirmItem(name="pear", quantity=1, unit=None, category="auto"),
        ],
        pantry_db,
        _SYN,
    )

    assert result.added_count == 2 and skipped == []
    assert _names_on(saved) == ["plum"]
    pantry = {i.name for i in await get_pantry(pantry_db=pantry_db, today=TODAY)}
    assert {"leek", "pear"} <= pantry
    assert saved.plan is not None and saved.plan.stocked == ["leek", "pear"]


async def test_a_plan_edit_does_not_bring_back_as_new_a_line_that_is_already_in_the_pantry(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan_info(), _plan_sections("leek", "pear"), pantry_db=pantry_db)
    await stock_grocery_items(
        first.id, [ConfirmItem(name="leek", quantity=1, unit=None, category="auto")], pantry_db, _SYN
    )

    updated = await save_plan_grocery_list(
        _plan_info(), _plan_sections("leek", "pear", "kiwi"), pantry_db=pantry_db
    )

    assert _names_on(updated) == ["kiwi", "pear"]  # leek stays off: the pantry has it
    assert updated.reconcile is not None and updated.reconcile.added == ["kiwi"]
    assert updated.plan is not None and updated.plan.stocked == ["leek"]


async def test_a_stocked_line_the_plan_no_longer_needs_is_named_as_staying_in_the_pantry(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan_info(), _plan_sections("leek", "pear"), pantry_db=pantry_db)
    await stock_grocery_items(
        first.id, [ConfirmItem(name="leek", quantity=1, unit=None, category="auto")], pantry_db, _SYN
    )

    updated = await save_plan_grocery_list(_plan_info(), _plan_sections("pear"), pantry_db=pantry_db)

    assert updated.reconcile is not None and updated.reconcile.in_pantry == ["leek"]
    assert updated.plan is not None and updated.plan.stocked == []  # said once, not carried
    assert "leek" in {i.name for i in await get_pantry(pantry_db=pantry_db, today=TODAY)}


async def test_stocking_the_same_line_twice_is_skipped_not_an_error_and_adds_nothing_more(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan_info(), _plan_sections("leek"), pantry_db=pantry_db)
    item = ConfirmItem(name="leek", quantity=1, unit=None, category="auto")
    await stock_grocery_items(first.id, [item], pantry_db, _SYN)

    _saved, result, skipped = await stock_grocery_items(first.id, [item], pantry_db, _SYN)

    assert skipped == ["leek"] and result.added_count == 0
    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == "leek")
    assert row.quantity == 1


async def test_adding_a_stocked_name_back_by_hand_makes_it_an_ordinary_line_again(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan_info(), _plan_sections("leek"), pantry_db=pantry_db)
    await stock_grocery_items(
        first.id, [ConfirmItem(name="leek", quantity=1, unit=None, category="auto")], pantry_db, _SYN
    )

    again = await add_grocery_item("leek", pantry_db=pantry_db, synonym_map=_SYN)

    assert _names_on(again) == ["leek"]
    assert again.plan is not None and again.plan.stocked == []


# ---- what was BOUGHT is not what the line says ----------------------------------------


async def test_a_3_75_g_line_can_be_bought_as_a_500_g_bag_under_another_name(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("yeast", 3.75, "g"), _line("leek", 2))

    saved, result, _skipped = await stock_grocery_items(
        list_id,
        [
            ConfirmItem(
                name="dried yeast",
                grocery_line="yeast",
                quantity=500,
                unit="g",
                category="grain",
                expiry_date="2027-03-01",
            )
        ],
        pantry_db,
        _SYN,
    )

    assert result.added_count == 1
    stored = result.outcomes[0].stored_name  # the pantry's own spelling of what was bought
    row = next(i for i in await get_pantry(pantry_db=pantry_db, today=TODAY) if i.name == stored)
    assert (row.quantity, row.unit, row.category, row.expiry_date) == (500, "g", "grain", date(2027, 3, 1))
    # The line it answered is gone from the list (bought); the other line is exactly as it was.
    assert [i.name for s in saved.sections for i in s.items] == ["leek"]


async def test_stocking_never_rewrites_the_lines_it_does_not_answer(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("yeast", 3.75, "g"), _line("leek", 2))
    before = await get_grocery_list(list_id=list_id, pantry_db=pantry_db)
    assert before is not None
    leek_before = next(i for s in before.sections for i in s.items if i.name == "leek")

    saved, _r, _s = await stock_grocery_items(
        list_id, [ConfirmItem(name="yeast", quantity=500, unit="g", category="auto")], pantry_db, _SYN
    )

    leek_after = next(i for s in saved.sections for i in s.items if i.name == "leek")
    assert leek_after == leek_before


async def test_matching_is_read_only_and_names_the_line(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("tomato", 2))
    found = await match_list_lines(list_id, ["Tomatoes", "oats"], pantry_db, _SYN)
    assert [m["line"] for m in found] == ["tomato", None]
    after = await get_grocery_list(list_id=list_id, pantry_db=pantry_db)
    assert after is not None and [i.name for s in after.sections for i in s.items] == ["tomato"]


async def test_marking_bought_takes_only_the_named_line_and_never_touches_the_pantry(
    pantry_db: Database,
) -> None:
    list_id = await _list(pantry_db, _line("tomato", 2), _line("leek", 1))
    pantry_before = [i.name for i in await get_pantry(pantry_db=pantry_db, today=TODAY)]

    saved, bought, missing = await mark_lines_bought(list_id, ["tomato", "oats"], pantry_db, _SYN)

    assert bought == ["tomato"] and missing == ["oats"]
    assert [i.name for s in saved.sections for i in s.items] == ["leek"]
    assert saved.plan is not None and "tomato" in saved.plan.stocked  # a plan edit will not bring it back
    assert [i.name for i in await get_pantry(pantry_db=pantry_db, today=TODAY)] == pantry_before


async def test_marking_nothing_bought_changes_nothing(pantry_db: Database) -> None:
    list_id = await _list(pantry_db, _line("tomato", 2))
    saved, bought, missing = await mark_lines_bought(list_id, ["oats"], pantry_db, _SYN)
    assert bought == [] and missing == ["oats"]
    assert [i.name for s in saved.sections for i in s.items] == ["tomato"]
