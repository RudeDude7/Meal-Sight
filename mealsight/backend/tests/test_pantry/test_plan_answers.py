"""A record answers a need and stops applying when the need changes materially: bought and declined lines."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.grocery import get_grocery_list, save_plan_grocery_list, set_grocery_item_checked
from mealsight.pantry.grocery_edit import remove_grocery_items
from mealsight.pantry.grocery_suggest import stock_grocery_items
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
)

_S: dict[str, str] = {}
LATER = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()  # an evaluation made after the purchase
EARLIER = (datetime.now(UTC) - timedelta(days=1)).isoformat()  # one made before it


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5)


def _line(name: str, quantity: float | None, unit: str | None = "g") -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=quantity, unit=unit)] if quantity is not None else [],
        needed_for=["A"],
        importance="important",
        section="pantry",
        is_staple=False,
        verify_note=None,
    )


def _sections(*items: GroceryListItem) -> list[GroceryListSection]:
    return [GroceryListSection(section="pantry", items=list(items))]


async def _sync(db: Database, *items: GroceryListItem, at: str | None = None) -> GroceryList:
    return await save_plan_grocery_list(_plan(), _sections(*items), pantry_db=db, evaluated_at=at)


def _line_named(saved: GroceryList, name: str) -> GroceryListItem | None:
    return next((i for s in saved.sections for i in s.items if i.name == name), None)


def _amount(saved: GroceryList, name: str) -> tuple[float | None, str | None] | None:
    line = _line_named(saved, name)
    return (
        None
        if line is None or not line.quantities
        else (line.quantities[0].quantity, line.quantities[0].unit)
    )


async def _buy(db: Database, list_id: int, name: str, quantity: float, unit: str | None) -> None:
    await stock_grocery_items(
        list_id, [ConfirmItem(name=name, quantity=quantity, unit=unit, category="auto")], db, _S
    )


# ---- 5: a bought line and what the pantry holds --------------------------------------------------------


async def test_a_partial_purchase_comes_back_with_the_shortfall_when_the_plan_grows_stale_path(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")
    listed = await get_grocery_list(pantry_db=pantry_db)
    assert listed is not None and _line_named(listed, "flour") is None  # left the list

    grown = await _sync(
        pantry_db, _line("flour", 800)
    )  # no evaluated_at: the sections may predate the purchase

    assert _amount(grown, "flour") == (700, "g")  # 800 needed, 100 in the pantry
    line = _line_named(grown, "flour")
    assert line is not None and line.amount_text == "700 g"
    assert grown.plan is not None and "flour" not in grown.plan.stocked and "flour" not in grown.plan.answers


async def test_a_partial_purchase_comes_back_with_the_plans_own_number_on_the_fresh_path(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")

    # Worked out AFTER the purchase, so the 100 g is already counted: 700 is what is still needed.
    grown = await _sync(pantry_db, _line("flour", 700), at=LATER)

    assert _amount(grown, "flour") == (700, "g")  # as the plan says, not 600


async def test_an_evaluation_older_than_the_purchase_is_treated_as_stale(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")
    assert _amount(await _sync(pantry_db, _line("flour", 800), at=EARLIER), "flour") == (700, "g")


async def test_a_line_that_is_covered_stays_off_on_both_paths(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 500, "g")
    assert _line_named(await _sync(pantry_db, _line("flour", 500)), "flour") is None


async def test_a_tracked_container_is_measured_by_what_is_left_in_it(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await stock_grocery_items(
        first.id,
        [
            ConfirmItem(
                name="flour",
                quantity=1,
                unit="bag",
                category="auto",
                package_amount=100,
                package_amount_unit="g",
            )
        ],
        pantry_db,
        _S,
    )
    grown = await _sync(pantry_db, _line("flour", 800))
    assert _amount(grown, "flour") == (700, "g")


async def test_a_shortfall_below_the_grid_does_not_bring_a_line_back(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 800))
    await _buy(pantry_db, first.id, "flour", 799.996, "g")  # 0.004 g short: under the 0.01 step
    assert _line_named(await _sync(pantry_db, _line("flour", 800)), "flour") is None

    first = await _sync(pantry_db, _line("tomato", 6, "count"))
    await _buy(pantry_db, first.id, "tomato", 5.97, "count")  # 0.03 of a tomato: under 1/16
    assert _line_named(await _sync(pantry_db, _line("tomato", 6, "count")), "tomato") is None


async def test_a_shortfall_at_the_grid_does_bring_it_back(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 800))
    await _buy(pantry_db, first.id, "flour", 799.99, "g")  # 0.01 g short: one grid step
    assert _amount(await _sync(pantry_db, _line("flour", 800)), "flour") == (0.01, "g")

    first = await _sync(pantry_db, _line("tomato", 6, "count"))
    await _buy(pantry_db, first.id, "tomato", 5.9, "count")  # 0.1 of a tomato: over 1/16
    back = await _sync(pantry_db, _line("tomato", 6, "count"))
    assert _line_named(back, "tomato") is not None


async def test_a_row_that_is_gone_brings_the_line_back_as_before(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 500, "g")
    await pantry_db.execute("DELETE FROM pantry WHERE name = 'flour'")
    assert _amount(await _sync(pantry_db, _line("flour", 500)), "flour") == (500, "g")


# ---- 6: a declined line and the need it declined -------------------------------------------------------


async def test_a_dismissed_onion_returns_at_the_full_amount_when_the_plan_needs_more(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("onion", 1, "count"), _line("leek", 1, "count"))
    await remove_grocery_items(first.id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    assert (
        _line_named(await _sync(pantry_db, _line("onion", 1, "count"), _line("leek", 1, "count")), "onion")
        is None
    )

    back = await _sync(pantry_db, _line("onion", 3, "count"), _line("leek", 1, "count"))

    assert _amount(back, "onion") == (3, "count")  # the plan's own number, not 3 minus the 1 declined
    assert back.plan is not None and "onion" not in back.plan.dismissed and "onion" not in back.plan.answers


async def test_a_dismissed_line_that_left_the_plan_and_comes_back_is_a_new_need(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("onion", 1, "count"), _line("leek", 1, "count"))
    await remove_grocery_items(first.id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    gone = await _sync(pantry_db, _line("leek", 1, "count"))  # the plan stops needing onion
    assert gone.plan is not None and gone.plan.dismissed == ["onion"] and gone.plan.answers["onion"].left_plan

    back = await _sync(pantry_db, _line("onion", 1, "count"), _line("leek", 1, "count"))  # and needs it again
    assert _amount(back, "onion") == (1, "count")


async def test_a_dismissed_line_whose_need_has_not_grown_stays_off(pantry_db: Database) -> None:
    first = await _sync(pantry_db, _line("onion", 2, "count"))
    await remove_grocery_items(first.id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    for amount in (2, 1):
        assert _line_named(await _sync(pantry_db, _line("onion", amount, "count")), "onion") is None


async def test_remove_ticked_on_a_leek_never_stocked_returns_when_the_plan_needs_five(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("leek", 1, "count"), _line("pear", 1, "count"))
    await set_grocery_item_checked(first.id, "leek", True, pantry_db=pantry_db, synonym_map=_S)
    await remove_grocery_items(first.id, None, checked_only=True, pantry_db=pantry_db, synonym_map=_S)
    assert (await pantry_db.fetch_one("SELECT 1 FROM pantry WHERE name = 'leek'")) is None  # never stocked

    back = await _sync(pantry_db, _line("leek", 5, "count"), _line("pear", 1, "count"))

    assert _amount(back, "leek") == (5, "count")


# ---- what cannot be compared falls back ----------------------------------------------------------------


async def test_a_bought_line_with_no_quantity_stays_off_while_the_row_exists_and_returns_when_it_goes(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("basil", None, None))
    await stock_grocery_items(
        first.id, [ConfirmItem(name="basil", quantity=1, unit="jar", category="auto")], pantry_db, _S
    )
    assert _line_named(await _sync(pantry_db, _line("basil", None, None)), "basil") is None
    await pantry_db.execute("DELETE FROM pantry WHERE name = 'basil'")
    assert _line_named(await _sync(pantry_db, _line("basil", None, None)), "basil") is not None


async def test_a_bought_line_the_row_cannot_be_measured_against_stays_answered_while_it_is_held(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("honey", 2, "cup"))
    await stock_grocery_items(
        first.id, [ConfirmItem(name="honey", quantity=1, unit="jar", category="auto")], pantry_db, _S
    )
    # a jar with no size cannot be set against "2 cup" (or "5 cup"): the old rule, the row exists
    assert _line_named(await _sync(pantry_db, _line("honey", 5, "cup")), "honey") is None


async def test_a_declined_line_whose_unit_cannot_be_compared_lapses_only_on_return(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("honey", 2, "cup"), _line("leek", 1, "count"))
    await remove_grocery_items(first.id, ["honey"], pantry_db=pantry_db, synonym_map=_S)
    assert (
        _line_named(await _sync(pantry_db, _line("honey", 30, "tbsp"), _line("leek", 1, "count")), "honey")
        is None
    )
    await _sync(pantry_db, _line("leek", 1, "count"))  # leaves
    assert (
        _line_named(await _sync(pantry_db, _line("honey", 30, "tbsp"), _line("leek", 1, "count")), "honey")
        is not None
    )


# ---- old records behave as they did --------------------------------------------------------------------


async def test_a_plan_with_stocked_and_dismissed_but_no_answers_behaves_exactly_as_before(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500), _line("onion", 1, "count"), _line("leek", 1, "count"))
    await _buy(pantry_db, first.id, "flour", 100, "g")
    await remove_grocery_items(first.id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    stored = await pantry_db.fetch_one("SELECT plan FROM grocery_lists WHERE id = ?", (first.id,))
    assert stored is not None
    old = json.loads(stored["plan"])
    old.pop("answers"), old.pop("evaluated_at")  # a plan written before records existed
    await pantry_db.execute("UPDATE grocery_lists SET plan = ? WHERE id = ?", (json.dumps(old), first.id))

    back = await _sync(pantry_db, _line("flour", 800), _line("onion", 3, "count"), _line("leek", 1, "count"))

    assert (
        _line_named(back, "flour") is None
    )  # 100 g held against 800 g: the old rule only asks that a row exists
    assert _line_named(back, "onion") is None  # a dismissal with no recorded need never lapses
    assert back.plan is not None and back.plan.stocked == ["flour"] and back.plan.dismissed == ["onion"]


async def test_the_real_plans_shape_a_single_old_stocked_name_with_its_row_present_is_untouched(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("yeast", 1, "count"), _line("leek", 1, "count"))
    await _buy(pantry_db, first.id, "yeast", 1, "count")
    stored = await pantry_db.fetch_one("SELECT plan FROM grocery_lists WHERE id = ?", (first.id,))
    assert stored is not None
    old = json.loads(stored["plan"])
    old["answers"] = {}
    await pantry_db.execute("UPDATE grocery_lists SET plan = ? WHERE id = ?", (json.dumps(old), first.id))
    again = await _sync(pantry_db, _line("yeast", 1, "count"), _line("leek", 1, "count"))
    assert again.plan is not None and again.plan.stocked == ["yeast"] and _line_named(again, "yeast") is None


# ---- 5b: what a returning line IS ----------------------------------------------------------------------


async def test_the_remainder_of_a_partial_purchase_is_marked_so_and_the_summary_says_so(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")

    back = await _sync(pantry_db, _line("flour", 500))

    line = _line_named(back, "flour")
    assert line is not None and _amount(back, "flour") == (400, "g")
    assert line.remainder and not line.new_since_confirm
    assert back.reconcile is not None
    assert back.reconcile.remainder == ["flour"] and back.reconcile.added == []


async def test_a_plan_that_now_needs_more_than_was_bought_is_also_the_rest_of_that_purchase(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 500, "g")

    back = await _sync(pantry_db, _line("flour", 800))

    line = _line_named(back, "flour")
    assert line is not None and line.remainder and not line.new_since_confirm
    assert back.reconcile is not None and back.reconcile.remainder == ["flour"]


async def test_a_line_that_is_really_new_is_still_new_and_a_remainder_is_not_listed_as_added(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")

    back = await _sync(pantry_db, _line("flour", 500), _line("saffron", 1, None))

    saffron, flour = _line_named(back, "saffron"), _line_named(back, "flour")
    assert saffron is not None and saffron.new_since_confirm and not saffron.remainder
    assert flour is not None and flour.remainder and not flour.new_since_confirm
    assert back.reconcile is not None
    assert back.reconcile.added == ["saffron"] and back.reconcile.remainder == ["flour"]


async def test_the_remainder_mark_stays_through_later_syncs_until_the_line_is_bought(
    pantry_db: Database,
) -> None:
    first = await _sync(pantry_db, _line("flour", 500))
    await _buy(pantry_db, first.id, "flour", 100, "g")
    back = await _sync(pantry_db, _line("flour", 500))

    again = await _sync(pantry_db, _line("flour", 500))

    line = _line_named(again, "flour")
    assert line is not None and line.remainder
    assert again.reconcile is not None and again.reconcile.remainder == []  # said once, when it came back
    await _buy(pantry_db, back.id, "flour", 400, "g")
    assert _line_named(await _sync(pantry_db, _line("flour", 500)), "flour") is None
