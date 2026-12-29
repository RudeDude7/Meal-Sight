"""Leftovers: "cook once, eat twice", as a planning construct and nothing more.

A leftover day is a day with nothing to cook: the scheduler skips it (it is an off day to the
scheduler), and the day it is leftovers FROM cooks more servings. That is the whole feature. It never
touches the pantry, never creates an inventory row and never asks the user to report that the leftovers
were eaten. If they are not eaten the plan was wrong and nothing can know, which is acceptable only
because nothing downstream depends on it.

Rules, all checked here and nowhere else, and read from here by the day picker too: the plan the server
returns carries, for each cook day, the days that may become its leftovers (`leftover_options`), made by the
same functions that refuse a bad request, so the page offers exactly what the server will accept.
  - Only the user asks for it (a "leftover" day spec names the day it is leftovers from); the planner
    never proposes it, and the user chooses WHICH later day.
  - A leftover day comes AFTER its source, at most MAX_GAP_DAYS later, and a source has at most
    MAX_LEFTOVER_DAYS leftover days (one cook covers three days at most: food kept longer than that is
    a food-safety question the planner should not answer with a yes).
  - A leftover day cannot itself be a source (no chains). A day the user has locked, or one already cooked
    or already leftovers, is never a leftover day.
  - When the source is no longer cooked (the user removed it), its leftover days become ordinary open
    days again and the user is told. A broken request (no source, a source after the day, too many, too
    far) is a ValueError.

Pure: no database, no clock.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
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


def pair_blocker(specs: Sequence[PlanDaySpec], source: int, target: int) -> str | None:
    """Why `target` cannot be leftovers of `source`, from where they are and what the source is (None if it
    can). Used to refuse a bad request and to build the picker's list, so the two cannot disagree. Days are
    1-based in the wording, as the user counts them."""
    if not 0 <= source < len(specs) or not 0 <= target < len(specs):
        return f"day {target + 1} or day {source + 1} is not in the plan."
    if not source < target:
        return f"day {target + 1} must be leftovers from an EARLIER day, not day {source + 1}."
    if target - source > MAX_GAP_DAYS:
        return f"day {target + 1} is more than {MAX_GAP_DAYS} days after day {source + 1}."
    if specs[source].state == "leftover":
        return f"day {target + 1} is leftovers from day {source + 1}, which is itself leftovers."
    return None


def target_blocker(
    specs: Sequence[PlanDaySpec], source: int, target: int, pinned: Collection[int] = ()
) -> str | None:
    """Why `target` may not be CHOSEN as a new leftover day of `source`: the pair rules, and that the day is
    still free to change (not locked by the user, not already cooked, not already someone's leftovers)."""
    blocker = pair_blocker(specs, source, target)
    if blocker is not None:
        return blocker
    if specs[source].state == "off":
        return f"day {source + 1} is not cooked."
    if target in pinned:
        return f"day {target + 1} is locked."
    if specs[target].state == "done":
        return f"day {target + 1} is already cooked."
    if specs[target].state == "leftover":
        return f"day {target + 1} is already leftovers."
    if any(s.state == "leftover" and s.source_index == target for s in specs):
        # A day that is itself cooking for leftover days cannot become leftovers: no chains.
        return f"day {target + 1} is cooking for leftover days of its own."
    return None


def leftover_options(specs: Sequence[PlanDaySpec], source: int, pinned: Collection[int] = ()) -> list[int]:
    """The days that could become leftovers of `source`, earliest first. Empty when the source cannot be
    cooked, already covers as many days as one cook can, or nothing later and close enough is free."""
    covered = sum(1 for s in specs if s.state == "leftover" and s.source_index == source)
    if covered >= MAX_LEFTOVER_DAYS:
        return []
    return [t for t in range(source + 1, len(specs)) if target_blocker(specs, source, t, pinned) is None]


def move_options(
    specs: Sequence[PlanDaySpec], leftover_index: int, pinned: Collection[int] = ()
) -> list[int]:
    """The days a leftover day could be MOVED to: the days that could be leftovers of the same cook if this
    one were free, other than this one. Moving keeps the cook's servings (one leftover day either way), so the
    "a cook covers at most three days" limit does not apply; the day moved from is planned again."""
    spec = specs[leftover_index]
    if spec.state != "leftover" or spec.source_index is None:
        return []
    source = spec.source_index
    return [
        t
        for t in range(source + 1, len(specs))
        if t != leftover_index and target_blocker(specs, source, t, pinned) is None
    ]


def no_move_reason(
    specs: Sequence[PlanDaySpec], leftover_index: int, pinned: Collection[int] = ()
) -> str | None:
    """In words, why a leftover day cannot be moved (None when it can)."""
    if move_options(specs, leftover_index, pinned):
        return None
    return f"No other day within {MAX_GAP_DAYS} days of its cook is free."


def no_options_reason(specs: Sequence[PlanDaySpec], source: int, pinned: Collection[int] = ()) -> str | None:
    """In words, why `source` offers no leftover day (None when it does, or when nothing needs saying)."""
    if leftover_options(specs, source, pinned):
        return None
    covered = sum(1 for s in specs if s.state == "leftover" and s.source_index == source)
    if covered >= MAX_LEFTOVER_DAYS:
        return f"One cook covers at most {MAX_LEFTOVER_DAYS + 1} days."
    if source + 1 >= len(specs):
        return "No later day in this plan."
    return f"No day within {MAX_GAP_DAYS} days after it is free."


def resolve_leftovers(specs: list[PlanDaySpec], pinned: Collection[int] = ()) -> LeftoverPlan:
    """Checks every leftover spec and settles the ones whose source day is gone. A leftover day the user has
    locked (`pinned`) is a broken request: a locked day is never turned into leftovers."""
    out = list(specs)
    sources: dict[int, list[int]] = {}
    notices: list[str] = []
    for index, spec in enumerate(specs):
        if spec.state != "leftover":
            continue
        src = spec.source_index
        if src is None:
            raise ValueError(f"day {index + 1} is leftovers but names no day it is leftovers from.")
        blocker = pair_blocker(specs, src, index)
        if blocker is not None:
            raise ValueError(blocker)
        if index in pinned:
            raise ValueError(f"day {index + 1} is locked, so it cannot be leftovers.")
        if specs[src].state == "off":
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
