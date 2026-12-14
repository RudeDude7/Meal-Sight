"""Leftovers: "cook once, eat twice", as a planning construct and nothing more.

A leftover day is a day with nothing to cook: the scheduler skips it (it is an off day to the
scheduler), and the day it is leftovers FROM cooks more servings. That is the whole feature. It never
touches the pantry, never creates an inventory row and never asks the user to report that the leftovers
were eaten. If they are not eaten the plan was wrong and nothing can know, which is acceptable only
because nothing downstream depends on it.

Rules, all checked here and nowhere else:
  - Only the user asks for it (a "leftover" day spec names the day it is leftovers from); the planner
    never proposes it.
  - A leftover day comes AFTER its source, at most MAX_GAP_DAYS later, and a source has at most
    MAX_LEFTOVER_DAYS leftover days (one cook covers three days at most: food kept longer than that is
    a food-safety question the planner should not answer with a yes).
  - A leftover day cannot itself be a source (no chains).
  - When the source is no longer cooked (the user removed it), its leftover days become ordinary open
    days again and the user is told. A broken request (no source, a source after the day, too many, too
    far) is a ValueError.

Pure: no database, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mealsight.planning.models import PlanDaySpec

MAX_LEFTOVER_DAYS = 2
MAX_GAP_DAYS = 3


@dataclass(frozen=True)
class LeftoverPlan:
    specs: list[PlanDaySpec]
    # source day index -> its leftover day indices, ascending
    sources: dict[int, list[int]] = field(default_factory=dict)
    notices: list[str] = field(default_factory=list)


def resolve_leftovers(specs: list[PlanDaySpec]) -> LeftoverPlan:
    """Checks every leftover spec and settles the ones whose source day is gone."""
    out = list(specs)
    sources: dict[int, list[int]] = {}
    notices: list[str] = []
    for index, spec in enumerate(specs):
        if spec.state != "leftover":
            continue
        src = spec.source_index
        if src is None:
            raise ValueError(f"day {index + 1} is leftovers but names no day it is leftovers from.")
        if not 0 <= src < index:
            raise ValueError(f"day {index + 1} must be leftovers from an EARLIER day, not day {src + 1}.")
        if index - src > MAX_GAP_DAYS:
            raise ValueError(f"day {index + 1} is more than {MAX_GAP_DAYS} days after day {src + 1}.")
        source_state = specs[src].state
        if source_state == "leftover":
            raise ValueError(f"day {index + 1} is leftovers from day {src + 1}, which is itself leftovers.")
        if source_state == "off":
            out[index] = PlanDaySpec(state="open")
            notices.append(
                f"Day {index + 1} was leftovers from day {src + 1}, which is no longer cooked, "
                f"so day {index + 1} is a cook day again."
            )
            continue
        sources.setdefault(src, []).append(index)
    for src, days in sources.items():
        if len(days) > MAX_LEFTOVER_DAYS:
            raise ValueError(
                f"day {src + 1} can cover at most {MAX_LEFTOVER_DAYS} leftover days, got {len(days)}."
            )
    return LeftoverPlan(specs=out, sources=sources, notices=notices)
