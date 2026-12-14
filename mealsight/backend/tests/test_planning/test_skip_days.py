"""Skip days: an offer only when the history could not plausibly be chance."""

from __future__ import annotations

from datetime import date, timedelta

from mealsight.planning.skip_days import MIN_MEALS, MIN_WEEKS, WINDOW_DAYS, skip_evidence

TODAY = date(2026, 12, 14)  # a Monday


def _meals(skip_weekdays: set[int], every: int = 1, span: int = WINDOW_DAYS) -> list[date]:
    days = [TODAY - timedelta(days=n) for n in range(1, span)]
    return [d for i, d in enumerate(days) if d.weekday() not in skip_weekdays and i % every == 0]


def test_enough_history_names_the_weekdays_never_cooked() -> None:
    evidence = skip_evidence(_meals({1, 4}), TODAY)
    assert evidence.enough_history
    assert evidence.weekdays_never == [1, 4]


def test_too_few_meals_offers_nothing_even_if_a_weekday_is_empty() -> None:
    few = _meals({1}, every=4)
    assert len(few) < MIN_MEALS
    evidence = skip_evidence(few, TODAY)
    assert not evidence.enough_history and evidence.weekdays_never == []
    assert evidence.meals_logged == len(few)


def test_a_burst_in_two_weeks_is_not_a_pattern() -> None:
    burst = [TODAY - timedelta(days=n) for n in range(1, 15) for _ in range(2)]
    evidence = skip_evidence(burst, TODAY)
    assert len(burst) >= MIN_MEALS and evidence.weeks_covered < MIN_WEEKS
    assert not evidence.enough_history


def test_one_cook_on_a_weekday_removes_it_from_the_offer() -> None:
    meals = _meals({1, 4})
    tuesday = next(
        TODAY - timedelta(days=n) for n in range(1, 40) if (TODAY - timedelta(days=n)).weekday() == 1
    )
    assert skip_evidence([*meals, tuesday], TODAY).weekdays_never == [4]


def test_meals_older_than_the_window_are_ignored() -> None:
    old = [TODAY - timedelta(days=WINDOW_DAYS + 5 + n) for n in range(40)]
    assert skip_evidence(old, TODAY).meals_logged == 0
