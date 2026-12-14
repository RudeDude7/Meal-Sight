"""Variety ACROSS plans: what the user has recently cooked, been recommended or been shown in a plan.

check_repetition looks at a 7-day window of cooked meals, so a user who generates a plan every week
could be handed the same five dishes indefinitely from a 250-recipe corpus. This module turns three
different signals into one soft number per recipe, 0 to 1, that the scheduler subtracts
(planning/scheduler.py VARIETY_PENALTY_WEIGHT).

THE SIGNALS, strongest first, each fading linearly to nothing over its window:
  cooked       meal_history: it was actually eaten.            weight 1.0, 28 days
  planned      a plan the user was shown, cooked or not: it    weight 0.6, 28 days
               still shaped what they saw. Held by the browser, sent with the request.
  recommended  interaction_history: a recommendation shown.    weight 0.4, 14 days
A recipe's score is its strongest sighting. A dish cooked yesterday scores 0.96; one planned two weeks
ago 0.30.

WHAT THIS IS NOT. It is never a filter: a dish never disappears, it only has to be a better fit than
the alternatives to be chosen again. It is waived entirely for a dish the user rates highly (the
scheduler skips it when the rating adjustment is positive), so the rating lift and this penalty
never fight. At the default weight a recipe seen yesterday gives up 0.14 of a score whose dominant
term, the ingredient match, spans 0.5.

Pure: no database, no clock (the caller says how many days ago each sighting was).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Source = Literal["cooked", "planned", "recommended"]

# source -> (weight, window in days)
SOURCES: dict[str, tuple[float, int]] = {
    "cooked": (1.0, 28),
    "planned": (0.6, 28),
    "recommended": (0.4, 14),
}


@dataclass(frozen=True)
class Sighting:
    recipe_id: str
    source: Source
    days_ago: int


@dataclass(frozen=True)
class Seen:
    score: float
    note: str


def _ago(days: int) -> str:
    if days <= 0:
        return "today"
    return "yesterday" if days == 1 else f"{days} days ago"


def _note(sighting: Sighting) -> str:
    when = _ago(sighting.days_ago)
    if sighting.source == "cooked":
        return f"You cooked this {when}."
    if sighting.source == "planned":
        return f"It was in a plan you were shown {when}."
    return f"It was recommended {when}."


def variety_scores(sightings: Iterable[Sighting]) -> dict[str, Seen]:
    """Each recently seen recipe's score (its strongest sighting) and a sentence about that sighting."""
    best: dict[str, tuple[float, Sighting]] = {}
    for sighting in sightings:
        weight, window = SOURCES[sighting.source]
        if sighting.days_ago < 0 or sighting.days_ago >= window:
            continue
        score = weight * (1 - sighting.days_ago / window)
        if score > 0 and (sighting.recipe_id not in best or score > best[sighting.recipe_id][0]):
            best[sighting.recipe_id] = (score, sighting)
    return {rid: Seen(round(score, 4), _note(s)) for rid, (score, s) in best.items()}
