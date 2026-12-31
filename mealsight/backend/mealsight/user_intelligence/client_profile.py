"""A browser-held profile that overrides the server-side one for a single recommendation.

The backend has one shared profile and no notion of a user. Rather than add authentication, the browser keeps
its own preferences (localStorage) and sends them with each request; this module turns them into a
`UserProfile` for that request only. Nothing here writes to a database.

Where it plugs in: the `merge` node fetches the server profile and then calls `merge_perceptions` with it.
The overlay is applied to that fetched profile, so the stored preferences travel the SAME path the
server-side ones do (restriction union, deterministic backstop, soft defaults for servings and cook time,
dislikes and cuisine scores in ranking). There is no second merge path.

How the overlay combines with the server profile:
  * dietary_restrictions, disliked_ingredients: UNION. A restriction is never dropped by the overlay.
  * household_size, preferred_cook_time_minutes, protein_preference: the browser value wins when it is set.
  * favourite_cuisines: each seeds a preference score as weak evidence (see STATED_CUISINE_* below).
Only fields something actually reads are accepted. cooking_skill and budget_sensitivity are stored on the
server profile but read by nothing, so this schema rejects them.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mealsight.matching.cuisine import canonical_cuisine_label
from mealsight.perception.dietary import normalize_dietary_restriction
from mealsight.user_intelligence.models import UserProfile
from mealsight.user_intelligence.profile import DEFAULT_PROFILE_VALUES
from mealsight.user_intelligence.scoring import normalize_rating, pool_with_stated_rating

# A stated favourite cuisine is worth ONE pseudo-rating of 4 stars. One data point because it is a single
# statement, not repeated evidence; 4 stars (0.75) rather than 5 because "I like this" is weaker than a meal
# actually cooked and rated 5. Through the existing shrinkage toward 0.5 that is a score of 0.5625, below the
# 0.625 a single real 5-star meal earns, and it is outweighed by two real ratings.
STATED_CUISINE_DATA_POINTS = 1
STATED_CUISINE_STARS = 4

MAX_LIST_ITEMS = 30
MAX_ITEM_LENGTH = 60


def _clean_list(values: list[str]) -> list[str]:
    out: list[str] = []
    for raw in values:
        item = " ".join(raw.split())
        if len(item) > MAX_ITEM_LENGTH:
            # Refused, never cut: a name chopped at the limit is a different name, and nothing would say so.
            raise ValueError(
                f"Keep each entry to {MAX_ITEM_LENGTH} characters or fewer ({item[:20]}… is longer)."
            )
        if item and item.lower() not in {o.lower() for o in out}:
            out.append(item)
    return out


class ClientProfile(BaseModel):
    """What the browser may send. Every field is optional; an absent field leaves the server value alone."""

    model_config = ConfigDict(extra="forbid")

    dietary_restrictions: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    disliked_ingredients: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    household_size: int | None = Field(default=None, ge=1, le=12)
    preferred_cook_time_minutes: int | None = Field(default=None, ge=5, le=480)
    protein_preference: str | None = Field(default=None, max_length=MAX_ITEM_LENGTH)
    favourite_cuisines: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)

    @field_validator("dietary_restrictions")
    @classmethod
    def _known_restrictions(cls, values: list[str]) -> list[str]:
        # An unrecognized restriction is rejected, not silently dropped: losing a safety rule quietly is the
        # one failure this must not have.
        out: list[str] = []
        for raw in values:
            normalized = normalize_dietary_restriction(raw)
            if normalized is None:
                raise ValueError(f"unknown dietary restriction: {raw!r}")
            if normalized not in out:
                out.append(normalized)
        return out

    @field_validator("disliked_ingredients", "favourite_cuisines")
    @classmethod
    def _tidy(cls, values: list[str]) -> list[str]:
        return _clean_list(values)

    @field_validator("protein_preference")
    @classmethod
    def _tidy_protein(cls, value: str | None) -> str | None:
        cleaned = " ".join(value.split()) if value else ""
        return cleaned or None

    def is_empty(self) -> bool:
        return not self.model_dump(exclude_defaults=True)


def apply_client_profile(base: UserProfile | None, client: ClientProfile) -> UserProfile:
    """The server profile with the browser's preferences laid over it, for this request only."""
    if base is None:
        base = UserProfile(
            **DEFAULT_PROFILE_VALUES, cuisine_preferences={}, cuisine_preference_data_points={}
        )

    restrictions = list(base.dietary_restrictions)
    for item in client.dietary_restrictions:
        if item not in restrictions:
            restrictions.append(item)
    disliked = list(base.disliked_ingredients)
    for item in client.disliked_ingredients:
        if item.lower() not in {d.lower() for d in disliked}:
            disliked.append(item)

    scores = dict(base.cuisine_preferences)
    points = dict(base.cuisine_preference_data_points)
    for name in client.favourite_cuisines:
        label = canonical_cuisine_label(name)
        scores[label], points[label] = pool_with_stated_rating(
            scores.get(label),
            points.get(label, 0),
            normalize_rating(STATED_CUISINE_STARS),
            STATED_CUISINE_DATA_POINTS,
        )

    updates: dict[str, Any] = {
        "dietary_restrictions": restrictions,
        "disliked_ingredients": disliked,
        "cuisine_preferences": scores,
        "cuisine_preference_data_points": points,
    }
    if client.household_size is not None:
        updates["household_size"] = client.household_size
    if client.preferred_cook_time_minutes is not None:
        updates["preferred_cook_time_minutes"] = client.preferred_cook_time_minutes
    if client.protein_preference is not None:
        updates["protein_preference"] = client.protein_preference
    set_here = [
        k for k in ("household_size", "preferred_cook_time_minutes", "protein_preference") if k in updates
    ]
    updates["stored_fields"] = sorted({*base.stored_fields, *set_here})
    return base.model_copy(update=updates)
