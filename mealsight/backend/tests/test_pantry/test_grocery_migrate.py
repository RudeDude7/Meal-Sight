"""Lists saved by an older version are brought up to the current form: stored value = shown value.

These tests start from a list written the way the OLD code wrote it (a bought line left on the list marked
stocked, raw fractional counts, no `amount_text`), because that is what the failing page was reading. A test
that starts from a list the current code wrote would pass while the real list on disk was still wrong.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.mcp_servers.pantry_manager.serialization import grocery_list_to_dict
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.grocery import get_grocery_list
from mealsight.pantry.grocery_migrate import migrate_stored_lists
from mealsight.pantry.grocery_suggest import stock_grocery_items

_SYN: dict[str, str] = {}
_PLAN = {
    "plan_id": "p1",
    "start_date": "2026-12-21",
    "end_date": "2026-12-27",
    "day_count": 7,
    "recipes": ["A"],
    "dismissed": [],
}


def _old_line(name: str, quantities: list[dict[str, Any]], text: str | None, **flags: Any) -> dict[str, Any]:
    """A line as the old code stored it: the quantity text but no `amount_text`, counts left fractional."""
    return {
        "name": name,
        "quantities": quantities,
        "needed_for": ["A"],
        "importance": "important",
        "section": "produce",
        "is_staple": False,
        "verify_note": None,
        "quantity_text": text,
        "checked": False,
        "stocked": False,
        "manual": False,
        **flags,
    }


async def _store(db: Database, lines: list[dict[str, Any]], status: str = "active", plan: bool = True) -> int:
    return await db.execute(
        "INSERT INTO grocery_lists (status, items, plan) VALUES (?, ?, ?)",
        (status, json.dumps([{"section": "produce", "items": lines}]), json.dumps(_PLAN) if plan else None),
    )


def _lines(list_: Any) -> dict[str, Any]:
    return {i.name: i for s in list_.sections for i in s.items}


def _the_old_list() -> list[dict[str, Any]]:
    return [
        _old_line("nut", [], None, checked=True, stocked=True),  # bought and in the pantry already
        _old_line("carrot", [{"quantity": 0.25, "unit": None}], "0.25 carrot"),
        _old_line("onion", [{"quantity": 1.25, "unit": None}], "1.25 onions"),
        _old_line("egg", [{"quantity": 2.5, "unit": None}], "2.5 eggs"),
        _old_line(
            "potato", [{"quantity": 100.0, "unit": "g"}, {"quantity": 0.375, "unit": "kg"}], "475 g potato"
        ),
        _old_line("cacao", [{"quantity": 0.75, "unit": "tbsp"}], "0.75 tbsp cacao"),
        _old_line("avocado", [{"quantity": 2.5, "unit": None}], "2.5 avocados", manual=True),
    ]


async def test_a_bought_line_an_old_list_still_holds_leaves_the_basket_and_is_remembered(
    pantry_db: Database,
) -> None:
    await _store(pantry_db, _the_old_list())

    assert await migrate_stored_lists(pantry_db, _SYN) == 1

    stored = await get_grocery_list(pantry_db=pantry_db)
    assert stored is not None
    assert "nut" not in _lines(stored)  # nothing ticked-and-stocked is left to sit in "In the basket"
    assert [n for n, i in _lines(stored).items() if i.checked] == []
    assert stored.plan is not None and stored.plan.stocked == ["nut"]  # so a plan edit does not bring it back


async def test_countable_lines_become_whole_numbers_in_what_is_stored_and_in_what_is_said(
    pantry_db: Database,
) -> None:
    await _store(pantry_db, _the_old_list())

    await migrate_stored_lists(pantry_db, _SYN)

    stored = _lines(await get_grocery_list(pantry_db=pantry_db))
    assert [q.quantity for q in stored["carrot"].quantities] == [1]
    assert stored["carrot"].quantity_text == "1 carrot" and stored["carrot"].amount_text == "1"
    assert stored["onion"].quantities[0].quantity == 2 and stored["onion"].amount_text == "2"
    assert stored["egg"].quantities[0].quantity == 3 and stored["egg"].quantity_text == "3 eggs"
    # what is measured is left exactly as it was
    assert stored["cacao"].quantities[0].quantity == 0.75 and stored["cacao"].amount_text == "0.75 tbsp"


async def test_the_stored_value_and_the_displayed_value_agree_for_every_line(pantry_db: Database) -> None:
    await _store(pantry_db, _the_old_list())
    await migrate_stored_lists(pantry_db, _SYN)

    for item in _lines(await get_grocery_list(pantry_db=pantry_db)).values():
        for q in item.quantities:
            if q.quantity is not None and q.unit in (None, "count") and not item.manual:
                assert q.quantity == int(q.quantity), item.name  # a whole number, stored
                assert item.amount_text == str(int(q.quantity)), item.name  # and said as that number


async def test_a_weight_in_grams_and_one_in_kilograms_read_as_one_weight(pantry_db: Database) -> None:
    await _store(pantry_db, _the_old_list())

    await migrate_stored_lists(pantry_db, _SYN)

    potato = _lines(await get_grocery_list(pantry_db=pantry_db))["potato"]
    assert potato.amount_text == "475 g" and "plus" not in (potato.amount_text or "")
    assert [(q.quantity, q.unit) for q in potato.quantities] == [
        (100.0, "g"),
        (0.375, "kg"),
    ]  # the totals stay


async def test_a_line_the_user_typed_keeps_the_amount_they_typed(pantry_db: Database) -> None:
    await _store(pantry_db, _the_old_list())

    await migrate_stored_lists(pantry_db, _SYN)

    avocado = _lines(await get_grocery_list(pantry_db=pantry_db))["avocado"]
    assert avocado.quantities[0].quantity == 2.5 and avocado.amount_text == "2.5"


async def test_migrating_twice_changes_nothing_the_second_time(pantry_db: Database) -> None:
    await _store(pantry_db, _the_old_list())
    await migrate_stored_lists(pantry_db, _SYN)
    once = await pantry_db.fetch_one("SELECT items, plan FROM grocery_lists")

    assert await migrate_stored_lists(pantry_db, _SYN) == 0

    assert await pantry_db.fetch_one("SELECT items, plan FROM grocery_lists") == once


async def test_a_replaced_list_is_history_and_is_left_alone(pantry_db: Database) -> None:
    list_id = await _store(pantry_db, _the_old_list(), status="replaced")
    before = await pantry_db.fetch_one("SELECT items FROM grocery_lists WHERE id = ?", (list_id,))

    assert await migrate_stored_lists(pantry_db, _SYN) == 0

    assert await pantry_db.fetch_one("SELECT items FROM grocery_lists WHERE id = ?", (list_id,)) == before


async def test_a_list_with_no_plan_loses_its_bought_lines_too(pantry_db: Database) -> None:
    await _store(pantry_db, _the_old_list(), plan=False)

    await migrate_stored_lists(pantry_db, _SYN)

    stored = await get_grocery_list(pantry_db=pantry_db)
    assert stored is not None and "nut" not in _lines(stored) and stored.plan is None


async def test_what_the_page_receives_after_migrating_and_stocking_has_no_bought_line_left(
    pantry_db: Database,
) -> None:
    """The level the failure was seen at: the serialized list the page is given, not the model behind it."""
    lines = _the_old_list() + [
        _old_line("tomato", [{"quantity": 1.0, "unit": None}], "1 tomato", checked=True)
    ]
    list_id = await _store(pantry_db, lines)
    await migrate_stored_lists(pantry_db, _SYN)

    saved, _result, _skipped = await stock_grocery_items(
        list_id, [ConfirmItem(name="tomato", quantity=1, unit=None, category="auto")], pantry_db, _SYN
    )

    sent = grocery_list_to_dict(saved)
    on_screen = {i["name"]: i for s in sent["sections"] for i in s["items"]}
    assert [
        n for n, i in on_screen.items() if i["checked"] or i.get("stocked")
    ] == []  # nothing in the basket
    assert "tomato" not in on_screen and "nut" not in on_screen


@pytest.mark.parametrize("name", ["carrot", "onion", "egg"])
async def test_no_countable_line_is_left_fractional_after_migrating(pantry_db: Database, name: str) -> None:
    await _store(pantry_db, _the_old_list())
    await migrate_stored_lists(pantry_db, _SYN)

    quantity = _lines(await get_grocery_list(pantry_db=pantry_db))[name].quantities[0].quantity
    assert quantity is not None and quantity == int(quantity)


async def test_a_count_beside_a_weight_gets_its_noun_back_in_a_list_already_stored_the_old_way(
    pantry_db: Database,
) -> None:
    """An older write left "2 plus 6.25 g" beside the name; migrating rewrites it from the totals."""
    butter = _old_line(
        "butter",
        [{"quantity": 1.5, "unit": None}, {"quantity": 6.25, "unit": "g"}],
        "1.5 butters plus 6.25 g",
        amount_text="2 plus 6.25 g",
    )
    await _store(pantry_db, [butter])

    await migrate_stored_lists(pantry_db, _SYN)

    stored = _lines(await get_grocery_list(pantry_db=pantry_db))["butter"]
    assert stored.amount_text == "2 butters plus 6.25 g"
    assert stored.quantity_text == "2 butters plus 6.25 g"
