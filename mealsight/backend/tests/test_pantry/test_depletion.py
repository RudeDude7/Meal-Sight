"""A plan's days draw on the same pantry rows: the second day must see what the first one left."""

from __future__ import annotations

from typing import Any

from mealsight.pantry.depletion import PantryLedger

EGGS_NEEDED = [{"name": "Eggs", "quantity": 2, "unit": None, "importance": "critical"}]
MATCHED = [{"name": "egg", "recipe_name": "Eggs"}]


def _ledger(eggs: float = 2.0) -> PantryLedger:
    return PantryLedger([{"name": "egg", "quantity": eggs, "unit": None}])


def _both(ledger: PantryLedger, index: int, *, cookable: bool = True, lines: Any = None) -> Any:
    return ledger.day(index, lines or EGGS_NEEDED, MATCHED, servings=2, servings_base=2, cookable=cookable)


def _day(ledger: PantryLedger, index: int, *, cookable: bool = True, lines: Any = None) -> list[Any]:
    """What runs out on a day that could be cooked today."""
    return list(_both(ledger, index, cookable=cookable, lines=lines).now)


def test_two_eggs_cover_one_day_not_two() -> None:
    ledger = _ledger(2)

    first = _day(ledger, 0)
    second = _day(ledger, 1)

    assert first == []
    assert [(r.name, r.need, r.left, r.used_by) for r in second] == [("Eggs", 2.0, 0.0, [0])]
    assert second[0].short_by == 2.0


def test_the_third_day_is_checked_against_what_the_first_left_not_the_second() -> None:
    ledger = _ledger(2)
    _day(ledger, 0)
    _day(ledger, 1)  # runs out, so it does not draw

    third = _day(ledger, 2)

    assert [r.used_by for r in third] == [[0]]


def test_enough_for_every_day_runs_out_on_none() -> None:
    ledger = _ledger(6)

    assert [_day(ledger, i) for i in range(3)] == [[], [], []]


def test_a_day_that_needs_shopping_first_does_not_use_up_the_eggs() -> None:
    ledger = _ledger(2)

    _day(ledger, 0, cookable=False)

    assert _day(ledger, 1) == []


def test_a_line_short_with_no_earlier_day_involved_is_not_reported_as_running_out() -> None:
    ledger = _ledger(1)  # needs 2 on the very first day: the existing "have 1 of 2" display, not depletion

    assert _day(ledger, 0) == []


def test_an_amount_that_cannot_be_checked_is_never_said_to_run_out() -> None:
    ledger = PantryLedger([{"name": "egg", "quantity": None, "unit": None}])

    assert [_day(ledger, i) for i in range(3)] == [[], [], []]


def test_a_packaged_row_is_drawn_down_in_its_own_unit() -> None:
    row = {
        "name": "milk",
        "quantity": 1,
        "unit": "carton",
        "package_amount": 1000,
        "package_unit": "ml",
        "remaining_amount": 500,
    }
    lines = [{"name": "Milk", "quantity": 300, "unit": "ml", "importance": "important"}]
    matched = [{"name": "milk", "recipe_name": "Milk"}]
    ledger = PantryLedger([row])

    first = ledger.day(0, lines, matched, servings=2, servings_base=2, cookable=True).now
    second = ledger.day(1, lines, matched, servings=2, servings_base=2, cookable=True).now

    assert first == []
    assert [(r.left, r.unit, r.short_by) for r in second] == [(200.0, "ml", 100.0)]


def test_a_day_waiting_on_a_purchase_still_takes_its_eggs_once_it_is_cooked() -> None:
    """Day 0 needs saffron the pantry lacks, and 2 eggs; day 1 needs 2 eggs; the pantry has 2 eggs."""
    ledger = _ledger(2)

    waiting = _both(ledger, 0, cookable=False)
    later = _both(ledger, 1)

    # Today day 1 is fine: day 0 cannot be cooked, so it has taken nothing.
    assert later.now == []
    # Once the saffron is bought and day 0 is cooked, day 1 has no eggs: that is what to buy for.
    assert waiting.when_cooked == []
    assert [(r.name, r.short_by, r.used_by) for r in later.when_cooked] == [("Eggs", 2.0, [0])]


def test_the_two_readings_agree_on_what_runs_out_when_every_day_is_cookable() -> None:
    ledger = _ledger(6)

    days = [_both(ledger, i) for i in range(3)]

    assert [d.now for d in days] == [d.when_cooked for d in days] == [[], [], []]


def test_when_cooked_names_every_earlier_day_that_took_from_the_row() -> None:
    ledger = _ledger(2)

    days = [_both(ledger, i) for i in range(3)]

    # Today only day 0 is cookable and so only it has drawn; once cooked, days 0 and 1 both have.
    assert [r.used_by for r in days[2].now] == [[0]]
    assert [r.used_by for r in days[2].when_cooked] == [[0, 1]]


def test_fractional_days_share_one_tomato_by_the_quarter() -> None:
    """Single-serving days each use a quarter: four fit in one tomato, the fifth runs out. (Rounded up to a
    whole tomato each, the second day would already have run out.)"""
    tomato = [{"name": "Tomatoes", "quantity": 1, "unit": None, "importance": "important"}]
    matched = [{"name": "tomato", "recipe_name": "Tomatoes"}]
    ledger = PantryLedger([{"name": "tomato", "quantity": 1.0, "unit": None}])

    days = [
        list(ledger.day(i, tomato, matched, servings=1, servings_base=4, cookable=True).now) for i in range(5)
    ]

    assert days[:4] == [[], [], [], []]
    assert [(r.need, r.left) for r in days[4]] == [(0.25, 0.0)]
    assert days[4][0].used_by == [0, 1, 2, 3]
