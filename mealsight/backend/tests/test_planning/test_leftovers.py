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


# ---- which days may be chosen: one rule, read by the request check and by the picker ----------------------


from mealsight.planning.leftovers import (  # noqa: E402
    MAX_GAP_DAYS,
    leftover_options,
    no_options_reason,
    pair_blocker,
    target_blocker,
)


def _open(n: int) -> list[PlanDaySpec]:
    return [PlanDaySpec(state="open") for _ in range(n)]


def test_only_later_days_are_offered_never_the_same_day_or_an_earlier_one() -> None:
    assert leftover_options(_open(7), 3) == [4, 5, 6]
    assert pair_blocker(_open(7), 3, 3) is not None
    assert pair_blocker(_open(7), 3, 1) is not None


def test_a_day_more_than_three_after_the_cook_is_never_offered() -> None:
    assert MAX_GAP_DAYS == 3
    assert leftover_options(_open(8), 0) == [1, 2, 3]
    assert "more than 3 days" in (pair_blocker(_open(8), 0, 4) or "")


def test_a_day_outside_the_plan_is_never_offered() -> None:
    assert leftover_options(_open(3), 1) == [2]
    assert leftover_options(_open(3), 2) == []
    assert no_options_reason(_open(3), 2) == "No later day in this plan."
    assert pair_blocker(_open(3), 1, 5) is not None


def test_a_locked_day_is_not_offered_and_a_request_to_use_one_is_refused() -> None:
    assert leftover_options(_open(5), 0, pinned={2}) == [1, 3]
    assert target_blocker(_open(5), 0, 2, {2}) == "day 3 is locked."
    specs = [*_open(2), PlanDaySpec(state="leftover", source_index=0)]
    with pytest.raises(ValueError, match="locked"):
        resolve_leftovers(specs, pinned={2})


def test_a_cooked_a_leftover_or_an_off_cook_day_cannot_be_chosen_or_a_source() -> None:
    specs = [
        PlanDaySpec(state="open"),
        PlanDaySpec(state="done", recipe_id="r1"),
        PlanDaySpec(state="leftover", source_index=0),
        PlanDaySpec(state="off"),
        PlanDaySpec(state="locked", recipe_id="r4"),
    ]
    assert leftover_options(specs, 0) == [3]  # day 4 (index 3) is off, day 5 is beyond three days
    assert target_blocker(specs, 0, 1) == "day 2 is already cooked."
    assert target_blocker(specs, 0, 2) == "day 3 is already leftovers."
    assert leftover_options([PlanDaySpec(state="off"), *_open(3)], 0) == []


def test_a_day_that_already_has_a_recipe_is_offered_so_the_page_can_ask_first() -> None:
    specs = [PlanDaySpec(state="open"), PlanDaySpec(state="locked", recipe_id="r1")]

    assert leftover_options(specs, 0) == [1]


def test_a_cook_that_already_covers_two_days_offers_none_and_says_so() -> None:
    specs = [
        PlanDaySpec(state="open"),
        PlanDaySpec(state="leftover", source_index=0),
        PlanDaySpec(state="leftover", source_index=0),
        PlanDaySpec(state="open"),
    ]

    assert leftover_options(specs, 0) == []
    assert no_options_reason(specs, 0) == "One cook covers at most 3 days."


def test_the_request_check_and_the_offer_agree_on_every_pair() -> None:
    """Whatever is offered is accepted, and whatever is accepted was offered."""
    base = [
        PlanDaySpec(state="open"),
        PlanDaySpec(state="locked", recipe_id="r1"),
        PlanDaySpec(state="off"),
        PlanDaySpec(state="open"),
        PlanDaySpec(state="open"),
        PlanDaySpec(state="open"),
    ]
    for source in range(len(base)):
        offered = set(leftover_options(base, source))
        for target in range(len(base)):
            specs = list(base)
            specs[target] = PlanDaySpec(state="leftover", source_index=source)
            try:
                resolve_leftovers(specs)
                accepted = specs[source].state != "off"
            except ValueError:
                accepted = False
            assert (target in offered) == accepted, (source, target)
