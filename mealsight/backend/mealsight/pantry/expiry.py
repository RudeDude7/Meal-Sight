"""The expiry model: where an item's expiry date comes from, and what "today" means when counting down to it.

An item's expiry has one of three SOURCES, and the difference is the point:

- "printed":   the user read an expiry date off the packaging and typed it in. It is what the carton says.
- "derived":   the user entered a manufacture date and how long the item lasts ("made 1 Nov, 6 months"); the
               expiry date is computed from those two facts, which the row keeps so they can be shown
               and edited.
- "estimated": nobody has said. The date is the day the item was added plus a shelf life guessed from a table
               (mealsight.pantry.shelf_life), so it is a guess about a typical item, not about this one.

Days are counted in CALENDAR days in one stated timezone. Expiry used to be computed against UTC while
the page showed the viewer's clock, which disagrees by a day for several hours around local midnight;
every caller now passes the viewer's zone (or gets UTC explicitly) and counts both "today" and the date
the item was added in that same zone.

Pure functions, no database, no LLM.
"""

from __future__ import annotations

import calendar
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mealsight.utils.pinned_clock import pinned_now

ExpirySource = Literal["estimated", "printed", "derived"]

DURATION_UNITS: tuple[str, ...] = ("days", "weeks", "months", "years")
# Generous limits: a printed date can already be in the past (an item found at the back of a cupboard), and a
# manufacture date cannot be in the future. The ceiling only stops a typo ("20266") from becoming a date.
MIN_EXPIRY_DATE = date(2000, 1, 1)
MAX_EXPIRY_YEARS_AHEAD = 30
MAX_DURATION_DAYS = 365 * 30

UTC_ZONE = ZoneInfo("UTC")


class ExpiryInputError(ValueError):
    """An expiry value that cannot be used; the message says what to change."""


def resolve_timezone(name: str | None) -> ZoneInfo:
    """The IANA zone for `name` ("America/New_York"), or UTC when none is given."""
    if not name:
        return UTC_ZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ExpiryInputError(f"{name!r} is not a recognised timezone.") from exc


def today_in(tz: ZoneInfo, now_utc: datetime | None = None) -> date:
    """The calendar date it is right now in `tz`. Under a pinned clock (the evaluation, MEALSIGHT_NOW) it is
    the pinned date, whatever the zone and whenever the run starts, so the days a pantry item has left do not
    depend on how long after the pantry was stamped the run began."""
    if now_utc is None and (pinned := pinned_now()) is not None:
        return pinned.date()
    now = now_utc or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return now.astimezone(tz).date()


def local_date_of_utc(timestamp: datetime, tz: ZoneInfo) -> date:
    """The calendar date, in `tz`, of a stored UTC timestamp (SQLite's CURRENT_TIMESTAMP is UTC, naive)."""
    aware = timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp
    return aware.astimezone(tz).date()


def parse_iso_date(value: object, field: str) -> date:
    """A strict YYYY-MM-DD date. Anything else is refused, never guessed at."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ExpiryInputError(f"{field} must be a real date written YYYY-MM-DD.") from exc
    if len(text) != 10:
        raise ExpiryInputError(f"{field} must be written YYYY-MM-DD.")
    return parsed


def check_expiry_date(expiry: date, today: date) -> date:
    if expiry < MIN_EXPIRY_DATE:
        raise ExpiryInputError("That expiry date is too far in the past to be right.")
    if expiry > add_duration(today, MAX_EXPIRY_YEARS_AHEAD, "years"):
        raise ExpiryInputError(
            f"An expiry date more than {MAX_EXPIRY_YEARS_AHEAD} years away is probably a typo."
        )
    return expiry


def add_duration(start: date, value: int, unit: str) -> date:
    """`start` plus a duration. Months and years are calendar months and years, clamped to the end of a short
    month (31 Jan plus 1 month is 28/29 Feb, not an error and not 3 March)."""
    if unit not in DURATION_UNITS:
        raise ExpiryInputError(f"The unit must be one of {', '.join(DURATION_UNITS)}.")
    if unit == "days":
        return start + timedelta(days=value)
    if unit == "weeks":
        return start + timedelta(weeks=value)
    months = value if unit == "months" else value * 12
    index = start.year * 12 + (start.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    if year > date.max.year:
        raise ExpiryInputError("That duration runs past the end of the calendar.")
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def derive_expiry(manufactured: date, value: int, unit: str, today: date) -> date:
    """The expiry date for "made on `manufactured`, lasts `value` `unit`"."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ExpiryInputError("How long it lasts must be a whole number, at least 1.")
    if manufactured > today + timedelta(days=1):
        raise ExpiryInputError("The manufacture date is in the future.")
    if manufactured < MIN_EXPIRY_DATE:
        raise ExpiryInputError("That manufacture date is too far in the past to be right.")
    expiry = add_duration(manufactured, value, unit)
    if (expiry - manufactured).days > MAX_DURATION_DAYS:
        raise ExpiryInputError("That is longer than any shelf life; check the number and the unit.")
    return check_expiry_date(expiry, today)


def estimated_expiry(added_utc: datetime, shelf_days: int | None, tz: ZoneInfo) -> date | None:
    """The guessed expiry: the (local) day the item was added plus its estimated shelf life."""
    if shelf_days is None:
        return None
    return local_date_of_utc(added_utc, tz) + timedelta(days=shelf_days)


def days_until(expiry: date | None, today: date) -> int | None:
    """Whole calendar days from `today` to `expiry`: 0 on the day, negative once past."""
    return None if expiry is None else (expiry - today).days
