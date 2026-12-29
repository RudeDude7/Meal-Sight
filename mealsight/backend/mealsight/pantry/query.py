"""get_pantry — reads back what's currently believed to be in the
pantry, with days_remaining computed per item.

Deterministic, no LLM calls.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal
from zoneinfo import ZoneInfo

from mealsight.config.settings import settings
from mealsight.db import get_pantry_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.amounts import fullness
from mealsight.pantry.expiry import days_until, estimated_expiry, resolve_timezone, today_in
from mealsight.pantry.models import FreshnessFilter, PantryItem
from mealsight.pantry.quantity_display import quantity_label


def _row_to_item(row: Any, today: date, tz: ZoneInfo) -> PantryItem:
    added_date = parse_sqlite_timestamp(row["added_date"])
    last_seen_date = parse_sqlite_timestamp(row["last_seen_date"])
    source: Literal["estimated", "printed", "derived"] = "estimated"
    stored = row["expiry_date"]
    if row["expiry_source"] in ("printed", "derived") and stored:
        source = row["expiry_source"]
        expiry: date | None = date.fromisoformat(stored)
    else:
        expiry = estimated_expiry(added_date, row["estimated_shelf_days"], tz)
    manufactured = row["manufactured_date"]
    return PantryItem(
        id=row["id"],
        name=row["name"],
        display_name=row["display_name"],
        quantity=row["quantity"],
        unit=row["unit"],
        category=row["category"],
        freshness_status=row["freshness_status"],
        estimated_shelf_days=row["estimated_shelf_days"],
        days_remaining=days_until(expiry, today),
        added_date=added_date,
        last_seen_date=last_seen_date,
        source=row["source"],
        expiry_date=expiry,
        expiry_source=source,
        manufactured_date=date.fromisoformat(manufactured) if manufactured and source == "derived" else None,
        duration_value=row["duration_value"] if source == "derived" else None,
        duration_unit=row["duration_unit"] if source == "derived" else None,
        vision_text=row["vision_text"],
        vision_confidence=row["vision_confidence"],
        vision_uncertain=bool(row["vision_uncertain"]),
        package_amount=row["package_amount"],
        package_unit=row["package_unit"],
        remaining_amount=row["remaining_amount"],
        fullness=fullness(row["remaining_amount"], row["package_amount"], row["quantity"]),
        sizes_differ=bool(row["sizes_differ"]),
        # No container count is claimed for containers of different sizes: only what is left is known.
        quantity_text=None if row["sizes_differ"] else quantity_label(row["quantity"], row["unit"]),
    )


async def get_pantry(
    category: str | None = None,
    freshness_filter: FreshnessFilter = "all",
    search: str | None = None,
    pantry_db: Database | None = None,
    timezone: str | None = None,
    today: date | None = None,
) -> list[PantryItem]:
    """Returns pantry items matching every given filter, each with
    days_remaining computed from estimated_shelf_days and added_date.

    freshness_filter:
        "all" — no freshness filtering at all.
        "fresh" — only items still comfortably within their shelf life: days_remaining is known and ABOVE
        settings.expiring_soon_days, and the condition a photo last observed (freshness_status, see below) is
        "fresh". It is the complement of "expiring_soon": nothing expired or expiring is ever "fresh". It used
        to test only the observed condition, which reads "fresh" for food that expired weeks ago.
        "expiring_soon" — only items whose days_remaining is known and
        at or below settings.expiring_soon_days (this includes items
        already past their estimated shelf life, i.e. days_remaining <= 0
        — those need attention at least as urgently as ones still
        counting down). Items with no known estimated_shelf_days are
        excluded from this filter, since there's nothing to compare.

    search matches as a case-insensitive substring against the item's
    stored (canonical) name, after running the search term through the
    same normalizer pantry names are stored under.

    days_remaining counts calendar days from `today` to each item's expiry date. `today` is the current
    date in `timezone` (an IANA name such as "America/New_York"; UTC when omitted), or the explicit date
    given. The zone also decides which calendar day an item counts as having been added on, so an item
    added at 9pm local time is one day old at 9pm the next day whichever zone the server runs in.
    """
    pantry_db = pantry_db or get_pantry_db()

    query = "SELECT * FROM pantry WHERE 1=1"
    params: list[Any] = []
    if category is not None:
        query += " AND category = ?"
        params.append(category)
    if search is not None:
        query += " AND name LIKE ?"
        params.append(f"%{normalize_ingredient(search)}%")
    query += " ORDER BY name"

    rows = await pantry_db.fetch_all(query, params)
    tz = resolve_timezone(timezone)
    today = today or today_in(tz)

    items: list[PantryItem] = []
    for row in rows:
        item = _row_to_item(row, today, tz)
        if freshness_filter == "fresh" and (
            item.days_remaining is None
            or item.days_remaining <= settings.expiring_soon_days
            or item.freshness_status != "fresh"
        ):
            continue
        if freshness_filter == "expiring_soon" and (
            item.days_remaining is None or item.days_remaining > settings.expiring_soon_days
        ):
            continue
        items.append(item)

    return items


def row_to_item(row: Any, timezone: str | None = None, today: date | None = None) -> PantryItem:
    """One pantry row as a PantryItem, counted against today's date in `timezone` (UTC when omitted)."""
    tz = resolve_timezone(timezone)
    return _row_to_item(row, today or today_in(tz), tz)
