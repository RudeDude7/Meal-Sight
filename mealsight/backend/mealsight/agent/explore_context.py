"""The shortlist and constraints the "what if I had these" explorer needs, from a finished run.

Built only for a run that found nothing cookable. It is carried in the recommendation result (so the
explore endpoint keeps no state and survives a restart) and holds nothing beyond what the run itself
used: recipe ids, the pantry names it matched against, and the constraints in force.
"""

from __future__ import annotations

from typing import Any

from mealsight.agent.nodes.match_rank import _pantry_and_unverified_names
from mealsight.agent.state import MealSightState
from mealsight.matching.explore import MAX_PANTRY_NAMES, MAX_POOL, ExploreContext, ExploreStock, fit_terms


def build_explore_context(state: MealSightState) -> dict[str, Any] | None:
    top = state.get("top_recommendation")
    if top is not None and top.get("available"):
        return None  # something is cookable: there is nothing to explore
    candidates = state.get("recipe_candidates") or []
    ids = [str(c.get("recipe_id") or c.get("id")) for c in candidates if c.get("recipe_id") or c.get("id")]
    if not ids:
        return None
    unified = state.get("unified_request")
    pantry_names, _ = _pantry_and_unverified_names(state)
    profile = state.get("user_profile") or {}
    context = ExploreContext(
        recipe_ids=ids[:MAX_POOL],
        pantry_names=list(dict.fromkeys(pantry_names))[:MAX_PANTRY_NAMES],
        dietary_restrictions=[str(r) for r in (getattr(unified, "dietary_restrictions", None) or [])],
        avoid_terms=fit_terms(
            [str(a) for a in (getattr(unified, "avoid_ingredients", None) or []) if a], "avoid"
        ),
        avoid_dishes=fit_terms(
            [str(d) for d in (getattr(unified, "avoid_dishes", None) or []) if d], "dishes"
        ),
        disliked_terms=fit_terms(
            [str(d) for d in (profile.get("disliked_ingredients") or []) if d], "disliked"
        ),
        pantry_rows=[
            ExploreStock(
                name=str(row["name"]),
                quantity=row.get("quantity"),
                unit=row.get("unit"),
                package_amount=row.get("package_amount"),
                package_unit=row.get("package_unit"),
                remaining_amount=row.get("remaining_amount"),
            )
            for row in (state.get("pantry_items") or [])[:MAX_PANTRY_NAMES]
            if row.get("name")
        ],
        servings=getattr(unified, "servings", None) or None,
    )
    return context.model_dump(mode="json")
