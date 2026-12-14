"""Which days of the week the user never cooks, and whether there is enough history to say so.

An OFFER, never an imposition, and only when the evidence could not plausibly be chance. One missed
Tuesday is not a pattern: a person who cooks on any day at random with N meals logged has no meal on
a given weekday with probability (6/7)^N, which is 16% at 12 meals and 4.6% at 20. So the offer
needs at least MIN_MEALS cooked meals in the last WINDOW_DAYS, spread over at least MIN_WEEKS
different calendar weeks (so a burst in one fortnight does not count), and then only a weekday with
NO meals at all qualifies.

The weekday counts come from meal_history's dates, not from cooking_patterns: that table keeps a
running count per (weekday, hour) with no dates, so it cannot tell a month of data from a year, or a
pattern from one cook.

Pure: no database, no clock.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

WINDOW_DAYS = 56
MIN_MEALS = 20
MIN_WEEKS = 5


@dataclass(frozen=True)
class SkipEvidence:
    enough_history: bool
    meals_logged: int
    weeks_covered: int
    window_days: int = WINDOW_DAYS
    min_meals: int = MIN_MEALS
    min_weeks: int = MIN_WEEKS
    # 0 = Monday ... 6 = Sunday; only filled when there is enough history.
    weekdays_never: list[int] = field(default_factory=list)


def skip_evidence(meal_dates: Sequence[date], today: date) -> SkipEvidence:
    """What the last WINDOW_DAYS of cooked meals say about which weekdays are never cooked."""
    start = today - timedelta(days=WINDOW_DAYS)
    recent = [d for d in meal_dates if start <= d <= today]
    weeks = {d.isocalendar()[:2] for d in recent}
    enough = len(recent) >= MIN_MEALS and len(weeks) >= MIN_WEEKS
    never = [w for w in range(7) if not any(d.weekday() == w for d in recent)] if enough else []
    return SkipEvidence(
        enough_history=enough, meals_logged=len(recent), weeks_covered=len(weeks), weekdays_never=never
    )
