"""What a plan draws off the pantry, day by day: does the second day still have what the first one used?

THE GAP THIS CLOSES. A recipe's can_cook is decided once, against the whole pantry, before any day is
chosen. Three planned days that each call for the two eggs the pantry holds are therefore each "cookable",
though only one of them is. The per-day sufficiency check (pantry.sufficiency) has the same blind spot: it
compares each day with the full pantry. This keeps a running balance in day order and reports, for each day,
the lines the pantry covered at the start of the plan but that earlier days have already used up.

THE ARITHMETIC IS SUFFICIENCY'S, WHICH IS THE COOK'S. The same scaling, the same rounding up of a countable
item, the same unit and density conversion. Nothing here invents a quantity. A line sufficiency cannot check
(a jar with no amount entered, a recipe with no amount) cannot be said to run out, and is left alone: this
only ever reports a shortfall it can show with numbers.

WHICH DAYS DRAW. A day draws from the balance only when it is itself cookable (the scheduler's can_cook, and
nothing in it runs out). A day that needs shopping first has not been cooked, and a day that runs out is
waiting on a purchase; charging either to the days after it would make the plan look worse than it is, and
would drop days from a "plan only what I can cook" plan that become cookable the moment those are dropped.
The consequence is that the cookable days are always a set that can be cooked together.

WHAT IT DOES NOT CHANGE. A line that is short even against the whole pantry (have 1 of 3, no earlier day
involved) is still the display signal it was: it is shown, and does not stop the day being cookable.

Pure: no database, no model, no network.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict

from mealsight.pantry.sufficiency import LineCheck, check_sufficiency


class RunsOut(BaseModel):
    """One line the pantry could cover at the start of the plan but cannot on this day."""

    model_config = ConfigDict(frozen=True)

    name: str
    need: float
    left: float
    unit: str | None = None
    # The earlier days (indexes) that took from the same pantry row.
    used_by: list[int]
    # What the recipe says, when `need` is the next whole one up because the line is not divided (an egg).
    exact_need: float | None = None
    approximate: bool = False

    @property
    def short_by(self) -> float:
        return round(self.need - self.left, 4)


def _field(check: LineCheck) -> str:
    return "remaining_amount" if check.basis == "package" else "quantity"


class DayRunsOut(BaseModel):
    """What runs out on one day, on each of the two readings of the plan."""

    model_config = ConfigDict(frozen=True)

    # Only cookable days drew: what runs out for a day that could be cooked today.
    now: list[RunsOut]
    # Every day drew, as if cooked: what runs out once the days waiting on a purchase are cooked too.
    when_cooked: list[RunsOut]


class _Balance:
    """The pantry's rows as they stand after the days drawn so far."""

    def __init__(self, start: Sequence[Mapping[str, Any]]) -> None:
        self.rows = copy.deepcopy([dict(r) for r in start])
        self.drawn_by: dict[str, list[int]] = {}

    def runs_out(self, checked: Sequence[LineCheck], fine_at_start: set[str]) -> list[RunsOut]:
        return [
            RunsOut(
                name=c.name,
                need=c.need,
                left=c.have or 0.0,
                unit=c.unit,
                exact_need=c.exact_need,
                approximate=c.approximate,
                used_by=list(self.drawn_by.get(c.row or "", [])),
            )
            for c in checked
            if c.status == "short" and c.name in fine_at_start and c.need is not None
        ]

    def draw(self, day_index: int, lines: Sequence[LineCheck]) -> None:
        by_name = {str(r["name"]): r for r in self.rows if r.get("name")}
        for check in lines:
            row = by_name.get(check.row or "")
            if row is None or check.need is None:
                continue
            field = _field(check)
            held = row.get(field)
            if held is None:
                continue
            row[field] = max(0.0, float(held) - check.need)
            drawn = self.drawn_by.setdefault(str(check.row), [])
            if not drawn or drawn[-1] != day_index:
                drawn.append(day_index)


class PantryLedger:
    """Two running balances over the same pantry, because two different questions are asked of a plan.

    NOW: only cookable days draw. This answers "how many days can I cook from what I have", and is a set of
    days that can be cooked together.
    WHEN COOKED: every day draws, as if it will be cooked. This answers "what must I buy for the whole plan",
    the shopping list and the "all N if you buy X" claim. A day waiting on saffron still takes its eggs once
    the saffron is bought, so a later day that looked fine now runs short; counting only cookable days would
    promise a plan the purchase does not deliver.
    """

    def __init__(self, pantry_rows: Sequence[Mapping[str, Any]]) -> None:
        self._start = [dict(r) for r in pantry_rows]
        self._now = _Balance(self._start)
        self._cooked = _Balance(self._start)

    def day(
        self,
        day_index: int,
        recipe_lines: Sequence[Mapping[str, Any]],
        matched_items: Sequence[Mapping[str, Any]],
        *,
        servings: int,
        servings_base: int | float | None,
        cookable: bool,
    ) -> DayRunsOut:
        """Checks the day against both balances, then draws it down on each that applies."""
        at_start = check_sufficiency(
            recipe_lines, matched_items, self._start, servings=servings, servings_base=servings_base
        )
        fine_at_start = {c.name for c in at_start.checked if c.status == "sufficient"}
        now = check_sufficiency(
            recipe_lines, matched_items, self._now.rows, servings=servings, servings_base=servings_base
        )
        cooked = check_sufficiency(
            recipe_lines, matched_items, self._cooked.rows, servings=servings, servings_base=servings_base
        )
        out = DayRunsOut(
            now=self._now.runs_out(now.checked, fine_at_start),
            when_cooked=self._cooked.runs_out(cooked.checked, fine_at_start),
        )
        if cookable and not out.now:
            self._now.draw(day_index, now.checked)
        self._cooked.draw(day_index, cooked.checked)
        return out
