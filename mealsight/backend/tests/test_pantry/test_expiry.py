# ruff: noqa: E501  (long SQL and docstring prose)
"""The expiry model: printed dates, manufacture date plus duration, estimates, and what "today" means."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest

from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.pantry.edit import PantryEditError, edit_pantry_item
from mealsight.pantry.expiring import flag_expiring
from mealsight.pantry.expiry import (
    ExpiryInputError,
    add_duration,
    derive_expiry,
    parse_iso_date,
    resolve_timezone,
    today_in,
)
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.update import update_pantry

SYNONYMS: dict[str, str] = {}
TODAY = date(2026, 12, 12)


async def _insert(
    db: Database,
    name: str,
    *,
    added: str,
    shelf_days: int | None,
    category: str = "vegetable",
    quantity: float | None = 1.0,
    unit: str | None = "count",
) -> int:
    await db.execute(
        "INSERT INTO pantry (name, quantity, unit, category, estimated_shelf_days, added_date, last_seen_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, quantity, unit, category, shelf_days, added, added),
    )
    row = await db.fetch_one("SELECT id FROM pantry WHERE name = ?", (name,))
    assert row is not None
    return int(row["id"])


async def _edit(db: Database, item_id: int, changes: dict[str, Any], **kwargs: Any) -> Any:
    return await edit_pantry_item(item_id, changes, pantry_db=db, synonym_map=SYNONYMS, **kwargs)


# --- date arithmetic ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "value", "unit", "expected"),
    [
        (date(2026, 1, 31), 1, "months", date(2026, 2, 28)),  # clamped to the end of a short month
        (date(2024, 1, 31), 1, "months", date(2024, 2, 29)),  # leap year
        (date(2026, 11, 1), 6, "months", date(2027, 5, 1)),
        (date(2026, 12, 12), 1, "years", date(2027, 12, 12)),
        (date(2024, 2, 29), 1, "years", date(2025, 2, 28)),
        (date(2026, 12, 12), 2, "weeks", date(2026, 12, 26)),
        (date(2026, 12, 12), 10, "days", date(2026, 12, 22)),
        (date(2026, 11, 30), 3, "months", date(2027, 2, 28)),
    ],
)
def test_durations_add_as_calendar_units(start: date, value: int, unit: str, expected: date) -> None:
    assert add_duration(start, value, unit) == expected


def test_an_unknown_unit_is_refused() -> None:
    with pytest.raises(ExpiryInputError):
        add_duration(TODAY, 3, "fortnights")


@pytest.mark.parametrize(
    "bad", ["12/12/2026", "2026-13-01", "2026-02-30", "tomorrow", "20261212", "", "2026-1-5"]
)
def test_only_a_real_iso_date_is_accepted(bad: str) -> None:
    with pytest.raises(ExpiryInputError):
        parse_iso_date(bad, "The expiry date")


def test_deriving_refuses_a_future_manufacture_date_and_a_nonsense_duration() -> None:
    assert derive_expiry(date(2026, 11, 1), 6, "months", TODAY) == date(2027, 5, 1)
    with pytest.raises(ExpiryInputError, match="future"):
        derive_expiry(date(2027, 1, 1), 6, "months", TODAY)
    with pytest.raises(ExpiryInputError):
        derive_expiry(date(2026, 11, 1), 0, "months", TODAY)
    with pytest.raises(ExpiryInputError):
        derive_expiry(date(2026, 11, 1), 2.5, "months", TODAY)  # type: ignore[arg-type]
    with pytest.raises(ExpiryInputError):
        derive_expiry(date(2026, 11, 1), 500, "years", TODAY)


def test_an_unknown_timezone_is_refused_and_none_means_utc() -> None:
    assert resolve_timezone(None).key == "UTC"
    with pytest.raises(ExpiryInputError, match="timezone"):
        resolve_timezone("Mars/Olympus")


# --- the timezone off-by-one -------------------------------------------------------------------------


async def test_near_local_midnight_utc_and_the_viewers_clock_disagree_by_a_day(pantry_db: Database) -> None:
    """The bug. 8pm on 12 Dec in New York is already 1am on 13 Dec in UTC. An item added at 6:30pm New York
    time on the 12th (23:30 UTC) with a 3 day shelf life has all 3 days left on the viewer's calendar, but the
    UTC arithmetic the server used to apply counted it as one day old and reported 2."""
    await _insert(pantry_db, "spinach", added="2026-12-12 23:30:00", shelf_days=3)
    new_york = resolve_timezone("America/New_York")
    now_utc = datetime(2026, 12, 13, 1, 0, tzinfo=resolve_timezone("UTC"))  # 8pm on the 12th in New York

    assert today_in(new_york, now_utc) == date(2026, 12, 12)
    assert today_in(resolve_timezone("UTC"), now_utc) == date(2026, 12, 13)

    in_utc = (await get_pantry(pantry_db=pantry_db, timezone="UTC", today=date(2026, 12, 13)))[0]
    in_new_york = (
        await get_pantry(pantry_db=pantry_db, timezone="America/New_York", today=date(2026, 12, 12))
    )[0]
    assert in_utc.days_remaining == 2, "what the server used to say"
    assert in_new_york.days_remaining == 3, "what the viewer's own calendar says"
    assert in_new_york.expiry_date == date(2026, 12, 15)


async def test_the_day_an_item_was_added_is_counted_in_the_same_zone_as_today(pantry_db: Database) -> None:
    """Added at 01:00 UTC on the 13th is 8pm on the 12th in New York: it is a day-0 item there, not a day-1."""
    await _insert(pantry_db, "milk", added="2026-12-13 01:00:00", shelf_days=5, category="dairy")
    item = (await get_pantry(pantry_db=pantry_db, timezone="America/New_York", today=date(2026, 12, 12)))[0]
    assert item.days_remaining == 5


async def test_a_zone_east_of_utc_can_be_a_day_ahead(pantry_db: Database) -> None:
    await _insert(pantry_db, "bread", added="2026-12-12 20:00:00", shelf_days=2, category="grain")
    # 20:00 UTC on the 12th is 05:00 on the 13th in Tokyo; at 08:00 on the 13th in Tokyo it is day 0 of the item.
    item = (await get_pantry(pantry_db=pantry_db, timezone="Asia/Tokyo", today=date(2026, 12, 13)))[0]
    assert item.days_remaining == 2


async def test_flag_expiring_uses_the_same_today(pantry_db: Database) -> None:
    await _insert(pantry_db, "spinach", added="2026-12-12 23:30:00", shelf_days=3)
    utc = await flag_expiring(days_threshold=2, pantry_db=pantry_db, timezone="UTC", today=date(2026, 12, 13))
    ny = await flag_expiring(
        days_threshold=2, pantry_db=pantry_db, timezone="America/New_York", today=date(2026, 12, 12)
    )
    assert [i.name for i in utc] == ["spinach"], "2 days left in UTC arithmetic: inside the threshold"
    assert ny == [], "3 days left on the viewer's calendar: not yet expiring"


# --- estimated versus printed versus derived ---------------------------------------------------------


async def test_an_estimate_says_it_is_an_estimate(pantry_db: Database) -> None:
    await _insert(pantry_db, "carrot", added="2026-12-10 12:00:00", shelf_days=21)
    item = (await get_pantry(pantry_db=pantry_db, today=TODAY))[0]
    assert item.expiry_source == "estimated"
    assert item.expiry_date == date(2026, 12, 31), "added 10 Dec plus 21 days"
    assert item.days_remaining == 19 and item.manufactured_date is None and item.duration_value is None


async def test_a_printed_date_overrides_the_estimate_and_is_marked_as_printed(pantry_db: Database) -> None:
    item_id = await _insert(pantry_db, "yogurt", added="2026-12-10 12:00:00", shelf_days=10, category="dairy")
    result = await _edit(pantry_db, item_id, {"expiry_date": "2026-12-14"}, today=TODAY)
    assert result.action == "updated"
    assert result.item.expiry_source == "printed" and result.item.expiry_date == date(2026, 12, 14)
    assert result.item.days_remaining == 2, "the carton's date, not added + 10 days"
    assert result.item.estimated_shelf_days == 10, (
        "the estimate is kept, so clearing the date can return to it"
    )


async def test_a_derived_date_keeps_its_two_inputs(pantry_db: Database) -> None:
    item_id = await _insert(
        pantry_db, "tahini", added="2026-12-01 12:00:00", shelf_days=30, category="condiment"
    )
    result = await _edit(
        pantry_db,
        item_id,
        {"manufactured_date": "2026-11-01", "duration_value": 6, "duration_unit": "months"},
        today=TODAY,
    )
    item = result.item
    assert item.expiry_source == "derived" and item.expiry_date == date(2027, 5, 1)
    assert (item.manufactured_date, item.duration_value, item.duration_unit) == (
        date(2026, 11, 1),
        6,
        "months",
    )
    assert item.days_remaining == (date(2027, 5, 1) - TODAY).days


async def test_clearing_the_date_returns_to_the_estimate(pantry_db: Database) -> None:
    item_id = await _insert(pantry_db, "yogurt", added="2026-12-10 12:00:00", shelf_days=10, category="dairy")
    await _edit(pantry_db, item_id, {"expiry_date": "2026-12-14"}, today=TODAY)
    result = await _edit(pantry_db, item_id, {"expiry_date": None}, today=TODAY)
    assert result.item.expiry_source == "estimated" and result.item.days_remaining == 8
    row = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))
    assert row is not None and row["expiry_date"] is None and row["manufactured_date"] is None


async def test_setting_a_printed_date_replaces_a_derived_one(pantry_db: Database) -> None:
    item_id = await _insert(pantry_db, "tahini", added="2026-12-01 12:00:00", shelf_days=30)
    await _edit(
        pantry_db,
        item_id,
        {"manufactured_date": "2026-11-01", "duration_value": 6, "duration_unit": "months"},
        today=TODAY,
    )
    result = await _edit(pantry_db, item_id, {"expiry_date": "2027-01-01"}, today=TODAY)
    assert result.item.expiry_source == "printed"
    assert (result.item.manufactured_date, result.item.duration_value) == (None, None)


@pytest.mark.parametrize(
    ("changes", "parameter"),
    [
        ({"expiry_date": "next week"}, "expiry_date"),
        ({"expiry_date": "1999-01-01"}, "expiry_date"),
        ({"expiry_date": "2099-01-01"}, "expiry_date"),
        ({"expiry_date": "2026-12-14", "manufactured_date": "2026-11-01"}, "expiry_date"),
        ({"manufactured_date": "2026-11-01"}, "manufactured_date"),
        ({"manufactured_date": "2026-11-01", "duration_value": 6}, "manufactured_date"),
        (
            {"manufactured_date": "2027-06-01", "duration_value": 6, "duration_unit": "months"},
            "manufactured_date",
        ),
        (
            {"manufactured_date": "2026-11-01", "duration_value": 0, "duration_unit": "months"},
            "manufactured_date",
        ),
        (
            {"manufactured_date": "2026-11-01", "duration_value": 6, "duration_unit": "eons"},
            "manufactured_date",
        ),
    ],
)
async def test_bad_expiry_input_is_refused_naming_the_field_and_changes_nothing(
    pantry_db: Database, changes: dict[str, Any], parameter: str
) -> None:
    item_id = await _insert(pantry_db, "yogurt", added="2026-12-10 12:00:00", shelf_days=10)
    with pytest.raises(PantryEditError) as caught:
        await _edit(pantry_db, item_id, changes, today=TODAY)
    assert caught.value.code == "invalid" and caught.value.parameter == parameter
    row = await pantry_db.fetch_one("SELECT expiry_source FROM pantry WHERE id = ?", (item_id,))
    assert row is not None and row["expiry_source"] == "estimated"


async def test_a_date_already_in_the_past_is_allowed(pantry_db: Database) -> None:
    """An item found at the back of a cupboard really is past its date; refusing it would hide it."""
    item_id = await _insert(pantry_db, "beans", added="2026-12-10 12:00:00", shelf_days=365, category="grain")
    result = await _edit(pantry_db, item_id, {"expiry_date": "2026-12-01"}, today=TODAY)
    assert result.item.days_remaining == -11


async def test_renaming_keeps_a_date_the_user_set(pantry_db: Database) -> None:
    item_id = await _insert(
        pantry_db, "mystery meat", added="2026-12-10 12:00:00", shelf_days=2, category="other"
    )
    await _edit(pantry_db, item_id, {"expiry_date": "2026-12-20"}, today=TODAY)
    result = await _edit(pantry_db, item_id, {"name": "pork"}, today=TODAY)
    assert result.item.expiry_source == "printed" and result.item.expiry_date == date(2026, 12, 20)


async def test_merging_keeps_the_earlier_expiry_and_says_where_it_came_from(pantry_db: Database) -> None:
    mine = await _insert(
        pantry_db, "garbled pork", added="2026-12-10 12:00:00", shelf_days=4, category="protein"
    )
    other = await _insert(pantry_db, "pork", added="2026-12-11 12:00:00", shelf_days=4, category="protein")
    await _edit(pantry_db, other, {"expiry_date": "2026-12-30"}, today=TODAY)  # printed, later
    result = await _edit(pantry_db, mine, {"name": "pork"}, today=TODAY)
    # mine is estimated to expire 14 Dec; the other's printed date is 30 Dec: the earlier one wins.
    assert result.action == "merged"
    assert result.item.expiry_source == "estimated" and result.item.expiry_date == date(2026, 12, 14)

    third = await _insert(
        pantry_db, "other garbled", added="2026-12-10 12:00:00", shelf_days=4, category="protein"
    )
    await _edit(pantry_db, third, {"expiry_date": "2026-12-13"}, today=TODAY)  # printed, earlier
    result = await _edit(pantry_db, third, {"name": "pork"}, today=TODAY)
    assert result.item.expiry_source == "printed" and result.item.expiry_date == date(2026, 12, 13)


# --- how the rest of the system treats them ----------------------------------------------------------


async def test_a_photo_cannot_restart_a_printed_date_but_can_restart_an_estimate(pantry_db: Database) -> None:
    """A photo showing the item fresh contradicts a guessed shelf life; it cannot contradict the carton."""
    estimated = await _insert(pantry_db, "milk", added="2026-11-01 12:00:00", shelf_days=7, category="dairy")
    printed = await _insert(pantry_db, "cream", added="2026-11-01 12:00:00", shelf_days=7, category="dairy")
    await _edit(pantry_db, printed, {"expiry_date": "2026-12-01"}, today=TODAY)
    fresh = lambda name: PantryItemInput(  # noqa: E731
        name=name,
        quantity=1.0,
        unit="carton",
        category="dairy",
        freshness_status="fresh",
        freshness_observed=True,
    )
    await update_pantry([fresh("milk"), fresh("cream")], pantry_db=pantry_db, synonym_map=SYNONYMS)

    milk = await pantry_db.fetch_one("SELECT added_date FROM pantry WHERE id = ?", (estimated,))
    cream = await pantry_db.fetch_one(
        "SELECT added_date, expiry_source, expiry_date FROM pantry WHERE id = ?", (printed,)
    )
    assert milk is not None and not milk["added_date"].startswith("2026-11-01"), "the estimate restarted"
    assert cream is not None and cream["added_date"].startswith("2026-11-01"), (
        "the printed date was left alone"
    )
    assert (cream["expiry_source"], cream["expiry_date"]) == ("printed", "2026-12-01")


async def test_the_expiring_list_words_a_printed_date_differently_from_an_estimate(
    pantry_db: Database,
) -> None:
    est = await _insert(pantry_db, "lettuce", added="2026-12-01 12:00:00", shelf_days=5)
    pri = await _insert(pantry_db, "yogurt", added="2026-12-01 12:00:00", shelf_days=30, category="dairy")
    await _edit(pantry_db, pri, {"expiry_date": "2026-12-05"}, today=TODAY)
    assert est != pri
    items = {i.name: i for i in await flag_expiring(days_threshold=3, pantry_db=pantry_db, today=TODAY)}
    assert (
        "estimated shelf life" in items["lettuce"].suggested_action
        and items["lettuce"].expiry_source == "estimated"
    )
    assert (
        "date on the pack" in items["yogurt"].suggested_action and items["yogurt"].expiry_source == "printed"
    )


async def test_an_existing_database_gains_the_expiry_columns_without_losing_rows(tmp_path: Any) -> None:
    db = Database(tmp_path / "old.db", name="pantry", schema_path=SCHEMA_DIR / "pantry.sql")
    await db.executescript(
        "CREATE TABLE pantry (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, quantity REAL, unit TEXT, "
        "category TEXT NOT NULL, freshness_status TEXT DEFAULT 'fresh', estimated_shelf_days INTEGER, "
        "added_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, last_seen_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
        "source TEXT DEFAULT 'photo');"
        "INSERT INTO pantry (name, quantity, category, estimated_shelf_days) VALUES ('apple', 2, 'fruit', 30);"
    )
    await init_database(db, db.schema_path)
    await init_database(db, db.schema_path)  # idempotent
    row = await db.fetch_one("SELECT * FROM pantry WHERE name = 'apple'")
    assert row is not None and row["expiry_source"] == "estimated" and row["expiry_date"] is None
    assert row["quantity"] == 2
    item = (await get_pantry(pantry_db=db))[0]
    assert item.expiry_source == "estimated" and item.days_remaining is not None
    await db.close()
