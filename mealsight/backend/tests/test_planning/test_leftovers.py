"""Leftovers: which requests are valid, and what happens when the source day goes."""

from __future__ import annotations

import pytest

from mealsight.planning.leftovers import resolve_leftovers
from mealsight.planning.models import PlanDaySpec


def _left(src: int) -> PlanDaySpec:
    return PlanDaySpec(state="leftover", source_index=src)


OPEN = PlanDaySpec(state="open")


def test_a_leftover_day_is_recorded_against_its_source() -> None:
    plan = resolve_leftovers([OPEN, _left(0), OPEN])
    assert plan.sources == {0: [1]} and plan.notices == []


def test_one_cook_can_cover_two_leftover_days_and_no_more() -> None:
    assert resolve_leftovers([OPEN, _left(0), _left(0)]).sources == {0: [1, 2]}
    with pytest.raises(ValueError, match="at most 2"):
        resolve_leftovers([OPEN, _left(0), _left(0), _left(0)])


def test_a_leftover_day_too_long_after_its_cook_is_refused() -> None:
    with pytest.raises(ValueError, match="more than 3 days"):
        resolve_leftovers([OPEN, OPEN, OPEN, OPEN, _left(0)])


def test_leftovers_must_name_an_earlier_day() -> None:
    with pytest.raises(ValueError, match="names no day"):
        resolve_leftovers([OPEN, PlanDaySpec(state="leftover")])
    with pytest.raises(ValueError, match="EARLIER"):
        resolve_leftovers([_left(1), OPEN])
    with pytest.raises(ValueError, match="EARLIER"):
        resolve_leftovers([OPEN, _left(1)])


def test_a_leftover_day_cannot_be_the_source_of_another() -> None:
    with pytest.raises(ValueError, match="itself leftovers"):
        resolve_leftovers([OPEN, _left(0), _left(1)])


def test_when_the_source_is_removed_its_leftover_days_become_cook_days_and_the_user_is_told() -> None:
    plan = resolve_leftovers([PlanDaySpec(state="off"), _left(0)])
    assert plan.specs[1].state == "open" and plan.sources == {}
    assert "cook day again" in plan.notices[0]


def test_a_cooked_or_locked_source_keeps_its_leftover_days() -> None:
    done = PlanDaySpec(state="done", recipe_id="r1")
    locked = PlanDaySpec(state="locked", recipe_id="r1")
    assert resolve_leftovers([done, _left(0)]).sources == {0: [1]}
    assert resolve_leftovers([locked, _left(0)]).sources == {0: [1]}


def test_a_leftover_day_converted_back_is_simply_open() -> None:
    # The UI converts by sending "open" for that day: nothing to undo, nothing left behind.
    plan = resolve_leftovers([OPEN, OPEN])
    assert plan.sources == {} and plan.notices == []
