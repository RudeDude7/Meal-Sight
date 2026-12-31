"""The recommendation's freshness bonus: credit for using up food that is about to go.

It used to be a flat 0.15 for using ANY expiring item. That cannot tell one item with three days left
from four items that go tomorrow, and it also paid out for food that had already expired (an item up to
`settings.expired_grace_days` past its estimated shelf life is still in the expiring list, as a "check
it" item).

THE FORM. Each expiring item the recipe actually uses earns an urgency in (0, 1]: 1 for an item that goes
today or tomorrow, falling in a straight line to 1/W on the last day of the window, and 0 for anything
already expired. The urgencies are added and pass through 1 - exp(-sum): one urgent item earns about 63%
of the ceiling, two about 86%, three about 95%, and the curve never passes 1, so more items always help a
little less. The result is multiplied by FRESHNESS_BONUS_WEIGHT, the ceiling (0.15, what the flat bonus
paid), so the bonus can never outrank ingredient match.

THE WINDOW is the system's own: an item is in it because flag_expiring put it there (days_remaining at
most `settings.expiring_soon_days`). W is that same setting, so there is one meaning of "expiring".

One module, so the ranking and the reasoning that explains it read the same list of uses and cannot
disagree.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from mealsight.config.settings import settings
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.specificity import compare_specificity

# The most the freshness term can add: what the flat bonus paid, well under the match weight (0.6).
FRESHNESS_BONUS_WEIGHT = 0.15
# An expiring item with no days_remaining on record was still flagged by the system; it earns this much.
UNKNOWN_DAYS_URGENCY = 0.5


def urgency(days_remaining: Any, window_days: int | None = None) -> float:
    """0 for food that has expired; 1 for today or tomorrow; then a straight line down to 1/W on the last day
    of the window, and 0 past it (such an item is not in the expiring list at all)."""
    window = settings.expiring_soon_days if window_days is None else window_days
    if not isinstance(days_remaining, int | float):
        return UNKNOWN_DAYS_URGENCY
    days = int(days_remaining)
    if days < 0 or window <= 0 or days > window:
        return 0.0
    return min(1.0, (window + 1 - days) / window)


def expiring_uses(
    matched_items: Sequence[Any],
    expiring_items: Sequence[dict[str, Any]],
    window_days: int | None = None,
    partial_items: Sequence[Any] = (),
) -> list[dict[str, Any]]:
    """Each expiring pantry item the recipe uses, once, soonest first (name, recipe_line, days, urgency).

    A recipe line is satisfied by an expiring item when the two are the same ingredient in canonical form,
    or the item is a more specific cut or variety of the line (an expiring "chicken thigh" is what a recipe
    line "chicken" is cooked with). The matcher reports the RECIPE's canonical name, so comparing it with
    the raw pantry name would miss every specificity match.

    partial_items are the lines the pantry holds only a LESS specific form of ("chicken" for "chicken
    thighs"): the recipe is cooked with that item all the same, so it is a use of it too."""
    lines = [
        str(item["name"])
        for item in matched_items
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    ]
    partial_lines = {
        str(item["name"])
        for item in partial_items
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }
    lines += sorted(partial_lines - set(lines))
    uses: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in expiring_items:
        raw = item.get("name")
        if not raw:
            continue
        pantry = normalize_ingredient(str(raw))
        if pantry in seen:
            continue
        for line in lines:
            normalized = normalize_ingredient(line)
            fit = compare_specificity(normalized, pantry)
            if normalized == pantry or fit == "full" or (line in partial_lines and fit == "partial"):
                seen.add(pantry)
                days = item.get("days_remaining")
                uses.append(
                    {
                        "name": str(raw),
                        "recipe_line": line,
                        "days_remaining": days if isinstance(days, int | float) else None,
                        "urgency": urgency(days, window_days),
                    }
                )
                break
    uses.sort(key=lambda u: (u["days_remaining"] is None, u["days_remaining"] or 0))
    return uses


def freshness_bonus(uses: Sequence[dict[str, Any]], weight: float = FRESHNESS_BONUS_WEIGHT) -> float:
    """The freshness term for these uses: between 0 and `weight`, never above. The recommender uses the
    default ceiling; the meal planner passes its own weight and shares everything else (urgency, expired
    food earning nothing, saturation)."""
    total = sum(float(u["urgency"]) for u in uses)
    return weight * (1.0 - math.exp(-total))
