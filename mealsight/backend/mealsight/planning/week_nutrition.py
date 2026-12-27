"""The week's nutrition, with the same honesty about coverage that one recipe's figures carry.

calculate_nutrition gives PER-SERVING figures for a recipe and says how many of its ingredients had
nutrition data (coverage). A week is a sum of per-serving figures, one per EATING day (one serving each:
per person), so:
  - a leftover day is a second eating day for the same recipe: it adds that recipe's figures again, and
    is not a second day of cooking;
  - a day with partial ingredient coverage contributes a LOWER BOUND, and a day with none contributes
    nothing.

So a sum over days of mixed coverage is a floor, not a total, and is presented as one. How it is graded:
  complete  every eating day has all of its ingredients covered: the totals are exact (to the data's
            accuracy).
  partial   the days' average ingredient coverage is at least PARTIAL_MIN_COVERAGE: the totals are
            shown as "at least", with how many days are complete.
  poor      below that: no weekly figure is offered. Only the average over the days that ARE complete
            is given, labelled as exactly that.
Never a confident total from partial data, and never a divided-by-seven average of a floor.

Pure: no database, no clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PARTIAL_MIN_COVERAGE = 0.75
FIELDS = ("calories", "protein_g", "carbs_g", "fat_g", "fiber_g", "sodium_mg")


@dataclass(frozen=True)
class EatingDay:
    date: str
    recipe_name: str
    leftover: bool
    # calculate_nutrition's result for the recipe (per serving), or None when there is none.
    nutrition: dict[str, Any] | None


def _coverage(data: dict[str, Any] | None) -> float:
    """Share of the recipe's ingredients that had nutrition data, 0 to 1 (0 when there is no result)."""
    if data is None or data.get("withheld"):
        return 0.0  # no figure was given for a withheld recipe, so it contributes nothing to the week
    total, covered = data.get("ingredients_total"), data.get("ingredients_covered")
    if isinstance(total, int) and isinstance(covered, int) and total > 0:
        return min(1.0, covered / total)
    pct = data.get("coverage_pct")
    return min(1.0, float(pct) / 100) if isinstance(pct, (int, float)) else 0.0


def _withheld_reason(data: dict[str, Any] | None) -> str | None:
    if data is None or not data.get("withheld"):
        return None
    note = data.get("coverage_note")
    return str(note) if note else None


def _no_figure_sentence(days: list[EatingDay]) -> str:
    """Which days have no figure, and which ingredients could not be measured: in words, no percentages."""
    parts = []
    for day in days:
        names = (day.nutrition or {}).get("unmeasured_ingredients") or []
        listed = [str(n).lower() for n in names[:3]]
        shown = (
            listed[0] if len(listed) == 1 else f"{', '.join(listed[:-1])} and {listed[-1]}" if listed else ""
        )
        parts.append(
            f"{day.recipe_name.strip()} ({shown} couldn't be measured)" if shown else day.recipe_name.strip()
        )
    unique = list(dict.fromkeys(parts))
    return f"No figure for {len(days)} day{'s' if len(days) != 1 else ''}: {'; '.join(unique)}."


def _sum(days: list[EatingDay]) -> dict[str, float]:
    totals = dict.fromkeys(FIELDS, 0.0)
    for day in days:
        for name in FIELDS:
            value = (day.nutrition or {}).get(name)
            if isinstance(value, (int, float)):
                totals[name] += float(value)
    return totals


def summarize_week(days: list[EatingDay]) -> dict[str, Any]:
    coverages = [_coverage(d.nutrition) for d in days]
    complete = [d for d, c in zip(days, coverages, strict=True) if c >= 1.0]
    none = [d for d, c in zip(days, coverages, strict=True) if c == 0.0]
    no_figure = [d for d in days if d.nutrition is not None and d.nutrition.get("withheld")]
    partial_count = len(days) - len(complete) - len(none)
    week_coverage = sum(coverages) / len(days) if days else 0.0
    if not days:
        confidence = "none"
    elif len(complete) == len(days):
        confidence = "complete"
    elif week_coverage >= PARTIAL_MIN_COVERAGE:
        confidence = "partial"
    else:
        confidence = "poor"

    totals = _sum(days)
    n, c = len(days), len(complete)
    if confidence == "none":
        note = "No eating days in this plan."
    elif confidence == "complete":
        note = f"Calculated from every ingredient on all {n} eating day{'s' if n != 1 else ''}."
    elif confidence == "partial":
        note = (
            f"At least these amounts: {c} of {n} eating days "
            f"{'has' if c == 1 else 'have'} full ingredient data, "
            f"{partial_count} {'is' if partial_count == 1 else 'are'} partly covered and {len(none)} "
            f"{'has' if len(none) == 1 else 'have'} none, so the real figures are higher."
        )
    else:
        note = (
            f"Not enough data for a weekly figure: only {c} of {n} eating days have full "
            "ingredient data."
            + (
                f" The average of those {c} day{'s' if c != 1 else ''} is shown instead."
                if c
                else " No day has full ingredient data."
            )
        )
    if no_figure:
        note += " " + _no_figure_sentence(no_figure)
    average: dict[str, float] | None = None
    if complete and confidence in ("partial", "poor"):
        average = {k: round(v / c, 1) for k, v in _sum(complete).items()}
    elif complete and confidence == "complete":
        average = {k: round(v / n, 1) for k, v in totals.items()}
    return {
        "per": "person, one serving per eating day",
        "confidence": confidence,
        "eating_days": n,
        "cooking_days": sum(1 for d in days if not d.leftover),
        "complete_days": c,
        "partial_days": partial_count,
        "no_data_days": len(none),
        "week_coverage": round(week_coverage, 3),
        "total_calories": round(totals["calories"], 1),
        "total_protein_g": round(totals["protein_g"], 1),
        "total_carbs_g": round(totals["carbs_g"], 1),
        "total_fat_g": round(totals["fat_g"], 1),
        "total_fiber_g": round(totals["fiber_g"], 1),
        "total_sodium_mg": round(totals["sodium_mg"], 1),
        "average_per_complete_day": average,
        "days_with_nutrition": n - len(none),
        "no_figure_days": len(no_figure),
        "days_total": n,
        "coverage_note": note,
        "days": [
            {
                "date": d.date,
                "recipe_name": d.recipe_name,
                "leftover": d.leftover,
                "coverage_pct": None
                if d.nutrition is None or d.nutrition.get("withheld")
                else round(cov * 100),
                "withheld_reason": _withheld_reason(d.nutrition),
            }
            for d, cov in zip(days, coverages, strict=True)
        ],
    }
