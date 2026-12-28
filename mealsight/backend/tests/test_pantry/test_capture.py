# ruff: noqa: E501  (long test names and fixtures)
"""Grocery capture: proposals that write nothing, and confirmation that writes only what was reviewed."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from mealsight.api.scans import ScanStore
from mealsight.db.connection import Database
from mealsight.pantry.capture import (
    CROWDED_ITEM_COUNT,
    MAX_CONFIRM_ITEMS,
    ConfirmItem,
    DetectedItem,
    confirm_items,
    propose_items,
)
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.update import update_pantry

TODAY = date(2026, 12, 12)
SYNONYMS = {"tomatoes": "tomato"}


async def _rows(db: Database) -> dict[str, Any]:
    return {r["name"]: r for r in await db.fetch_all("SELECT * FROM pantry")}


async def _stock(
    db: Database, name: str, quantity: float | None, unit: str | None, category: str = "fruit"
) -> None:
    await update_pantry(
        [PantryItemInput(name=name, quantity=quantity, unit=unit, category=category)],
        pantry_db=db,
        synonym_map=SYNONYMS,
    )


def _item(name: str, **kw: Any) -> ConfirmItem:
    return ConfirmItem(name=name, **kw)


async def _confirm(db: Database, items: list[ConfirmItem], **kw: Any) -> Any:
    return await confirm_items(items, pantry_db=db, synonym_map=SYNONYMS, today=TODAY, **kw)


# --- proposals ---------------------------------------------------------------------------------------


async def test_proposals_prefill_what_vision_found_and_never_invent_the_rest(pantry_db: Database) -> None:
    detected = [
        DetectedItem("banana", 3.0, "count", "fruit", "fresh", "high"),
        DetectedItem("granola", None, None, "grain"),
    ]
    proposal = await propose_items(detected, pantry_db=pantry_db, today=TODAY)
    banana, granola = proposal.items
    assert (banana.quantity, banana.unit, banana.confidence) == (3.0, "count", "high")
    assert (granola.quantity, granola.unit, granola.freshness) == (None, None, None), "unknown stays unknown"
    assert banana.estimated_shelf_days == 7 and banana.estimated_expiry_date == TODAY + timedelta(days=7)
    assert granola.estimated_shelf_days == 365, (
        "the estimate comes from the shelf-life table's category default"
    )


async def test_a_scan_writes_nothing(pantry_db: Database) -> None:
    await propose_items([DetectedItem("banana", 3.0, "count", "fruit")], pantry_db=pantry_db, today=TODAY)
    assert await get_pantry(pantry_db=pantry_db) == []


async def test_a_proposal_says_what_the_pantry_already_holds(pantry_db: Database) -> None:
    await _stock(pantry_db, "banana", 2.0, "count")
    proposal = await propose_items(
        [DetectedItem("banana", 3.0, "count", "fruit")], pantry_db=pantry_db, today=TODAY
    )
    existing = proposal.items[0].existing
    assert existing is not None and (existing.quantity, existing.unit) == (2.0, "count")
    fresh = await propose_items(
        [DetectedItem("kiwi", 1.0, "count", "fruit")], pantry_db=pantry_db, today=TODAY
    )
    assert fresh.items[0].existing is None


async def test_one_form_per_ingredient_when_vision_lists_it_twice(pantry_db: Database) -> None:
    detected = [
        DetectedItem("tomato", 2.0, "count", "vegetable"),
        DetectedItem("tomato", 1.0, "count", "vegetable"),
    ]
    proposal = await propose_items(detected, pantry_db=pantry_db, today=TODAY)
    assert [(i.name, i.quantity) for i in proposal.items] == [("tomato", 3.0)]
    mixed = [
        DetectedItem("tomato", 2.0, "count", "vegetable"),
        DetectedItem("tomato", 1.0, "kg", "vegetable"),
    ]
    kept = await propose_items(mixed, pantry_db=pantry_db, today=TODAY)
    assert [(i.name, i.quantity, i.unit) for i in kept.items] == [("tomato", 2.0, "count")], (
        "units differ: not summed"
    )


async def test_nothing_found_is_an_empty_proposal_and_twenty_items_are_all_proposed(
    pantry_db: Database,
) -> None:
    empty = await propose_items([], pantry_db=pantry_db, today=TODAY)
    assert empty.items == [] and empty.identified_count == 0 and empty.crowded is False
    twenty = [DetectedItem(f"item {i}", 1.0, "count", "other") for i in range(20)]
    crowded = await propose_items(twenty, pantry_db=pantry_db, today=TODAY)
    assert crowded.identified_count == 20 and len(crowded.items) == 20 and crowded.crowded is True
    seven = await propose_items(twenty[: CROWDED_ITEM_COUNT - 1], pantry_db=pantry_db, today=TODAY)
    assert seven.crowded is False


# --- confirmation ------------------------------------------------------------------------------------


async def test_a_confirmed_new_item_is_written_with_the_fields_the_user_set(pantry_db: Database) -> None:
    result = await _confirm(pantry_db, [_item("Kiwi", quantity=4, unit="count", category="fruit")])
    assert [(o.status, o.stored_name, o.quantity_after) for o in result.outcomes] == [("added", "kiwi", 4.0)]
    row = (await _rows(pantry_db))["kiwi"]
    assert (row["quantity"], row["unit"], row["category"], row["expiry_source"]) == (
        4.0,
        "count",
        "fruit",
        "estimated",
    )


async def test_a_typed_name_goes_through_the_normal_canonicalisation(pantry_db: Database) -> None:
    await _confirm(pantry_db, [_item("Tomatoes", quantity=2, unit="count", category="vegetable")])
    assert "tomato" in await _rows(pantry_db)


async def test_a_printed_date_and_a_derived_date_are_recorded_with_their_source(pantry_db: Database) -> None:
    await _confirm(
        pantry_db,
        [
            _item("yogurt", quantity=1, unit="tub", category="dairy", expiry_date="2026-12-20"),
            _item(
                "tahini",
                quantity=1,
                unit="jar",
                category="condiment",
                manufactured_date="2026-11-01",
                duration_value=6,
                duration_unit="months",
            ),
        ],
    )
    rows = await _rows(pantry_db)
    assert (rows["yogurt"]["expiry_source"], rows["yogurt"]["expiry_date"]) == ("printed", "2026-12-20")
    assert (rows["tahini"]["expiry_source"], rows["tahini"]["expiry_date"]) == ("derived", "2027-05-01")


async def test_add_is_the_default_and_puts_the_purchase_on_top_of_what_is_there(pantry_db: Database) -> None:
    await _stock(pantry_db, "banana", 2.0, "count")
    before = (await _rows(pantry_db))["banana"]["added_date"]
    result = await _confirm(pantry_db, [_item("banana", quantity=3, unit="count", category="fruit")])
    assert [(o.status, o.quantity_after) for o in result.outcomes] == [("increased", 5.0)]
    assert (await _rows(pantry_db))["banana"]["added_date"] == before, (
        "the stock's age is not reset by a top-up"
    )


async def test_replace_sets_the_quantity_to_exactly_what_was_confirmed(pantry_db: Database) -> None:
    await _stock(pantry_db, "banana", 2.0, "count")
    result = await _confirm(
        pantry_db, [_item("banana", quantity=3, unit="count", category="fruit", mode="replace")]
    )
    assert [(o.status, o.quantity_after) for o in result.outcomes] == [("replaced", 3.0)]


async def test_confirming_the_same_item_twice_in_one_request_adds_twice(pantry_db: Database) -> None:
    """Documented, and why the API spends a single-use ticket: the write itself has no memory of a prior request."""
    result = await _confirm(
        pantry_db, [_item("lime", quantity=2, category="fruit"), _item("lime", quantity=2, category="fruit")]
    )
    assert [o.status for o in result.outcomes] == ["added", "increased"]
    assert (await _rows(pantry_db))["lime"]["quantity"] == 4.0


async def test_a_unit_that_conflicts_with_the_stored_one_fails_alone_and_the_rest_are_written(
    pantry_db: Database,
) -> None:
    await _stock(pantry_db, "flour", 2.0, "kg", category="grain")
    result = await _confirm(
        pantry_db,
        [
            _item("flour", quantity=3, unit="bag", category="grain"),
            _item("kiwi", quantity=1, unit="count", category="fruit"),
        ],
    )
    bad, good = result.outcomes
    assert bad.status == "failed" and "kg" in (bad.error or "") and "Replace" in (bad.error or "")
    assert good.status == "added"
    assert (result.added_count, result.failed_count) == (1, 1)
    assert (await _rows(pantry_db))["flour"]["quantity"] == 2.0, "the conflicting item changed nothing"


async def test_an_unknown_quantity_adds_the_item_without_inventing_one(pantry_db: Database) -> None:
    result = await _confirm(pantry_db, [_item("granola", category="grain")])
    assert result.outcomes[0].status == "added" and result.outcomes[0].quantity_after is None


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"name": "  "}, "name"),
        ({"name": "x" * 200}, "name"),
        ({"name": "kiwi", "quantity": 0}, "Quantity"),
        ({"name": "kiwi", "quantity": -2}, "Quantity"),
        ({"name": "kiwi", "category": "snacks"}, "Category"),
        ({"name": "kiwi", "expiry_date": "soon"}, "expiry"),
    ],
)
async def test_an_unusable_item_fails_with_a_reason_and_writes_nothing(
    pantry_db: Database, kwargs: dict[str, Any], fragment: str
) -> None:
    result = await _confirm(pantry_db, [ConfirmItem(**kwargs)])
    assert (
        result.outcomes[0].status == "failed" and fragment.lower() in (result.outcomes[0].error or "").lower()
    )
    assert await get_pantry(pantry_db=pantry_db) == []


async def test_a_bad_date_does_not_leave_a_half_written_item_behind(pantry_db: Database) -> None:
    """The date is checked before the row is written, so a refused date leaves nothing in the pantry."""
    result = await _confirm(
        pantry_db, [_item("kiwi", quantity=1, category="fruit", expiry_date="2026-13-45")]
    )
    assert result.outcomes[0].status == "failed" and "date" in (result.outcomes[0].error or "").lower()
    assert await get_pantry(pantry_db=pantry_db) == []
    await _confirm(pantry_db, [_item("plum", quantity=1, category="fruit")])
    again = await _confirm(pantry_db, [_item("plum", quantity=5, category="fruit", expiry_date="not a date")])
    assert again.outcomes[0].status == "failed"
    assert (await _rows(pantry_db))["plum"]["quantity"] == 1.0, (
        "a refused item changes nothing, even when it exists"
    )


async def test_too_many_items_in_one_confirmation_is_refused(pantry_db: Database) -> None:
    many = [_item(f"item {i}", quantity=1) for i in range(MAX_CONFIRM_ITEMS + 1)]
    with pytest.raises(PantryEditError):
        await _confirm(pantry_db, many)


# --- the single-use ticket ---------------------------------------------------------------------------


def test_a_scan_ticket_can_be_spent_exactly_once() -> None:
    store = ScanStore()
    ticket = store.issue()
    assert store.spend(ticket) is True
    assert store.spend(ticket) is False, "pressing Confirm twice cannot add the groceries twice"
    assert store.spend("never-issued") is False


def test_a_ticket_expires() -> None:
    store = ScanStore(ttl_seconds=-1)
    assert store.spend(store.issue()) is False


async def test_auto_category_works_the_category_out_from_the_name(pantry_db: Database) -> None:
    result = await _confirm(pantry_db, [_item("ketchup", category="auto"), _item("kiwi", category="auto")])
    assert result.added_count == 2
    rows = await _rows(pantry_db)
    assert rows["ketchup"]["category"] == "condiment"
    assert rows["ketchup"]["estimated_shelf_days"] > 30, "a condiment, not the 7-day fallback"


async def test_a_name_that_is_only_packaging_words_is_refused_not_stored_as_an_empty_row(
    pantry_db: Database,
) -> None:
    result = await _confirm(pantry_db, [_item("fresh"), _item("!!!")])
    assert result.failed_count == 2 and result.added_count == 0
    assert await _rows(pantry_db) == {}


async def test_bag_and_bags_are_one_unit_so_a_photo_of_lettuce_is_not_refused_over_a_plural(
    pantry_db: Database,
) -> None:
    await _stock(pantry_db, "lettuce", 1, "bags", category="vegetable")

    result = await confirm_items(
        [ConfirmItem(name="lettuce", quantity=2, unit="bag", category="vegetable")],
        pantry_db=pantry_db,
        synonym_map=SYNONYMS,
        today=TODAY,
    )

    assert result.outcomes[0].status == "increased"
    assert (await _rows(pantry_db))["lettuce"]["quantity"] == 3


async def test_a_real_unit_mismatch_is_still_refused_with_the_reason(pantry_db: Database) -> None:
    await _stock(pantry_db, "lettuce", 1, "bags", category="vegetable")

    result = await confirm_items(
        [ConfirmItem(name="lettuce", quantity=2, unit="count", category="vegetable")],
        pantry_db=pantry_db,
        synonym_map=SYNONYMS,
        today=TODAY,
    )

    assert result.outcomes[0].status == "failed"
    assert "Your pantry counts lettuce in bags and this is count" in (result.outcomes[0].error or "")
