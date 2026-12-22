"""The fewest things to buy to cook a set of recipes: the what-if explorer, run until nothing is left.

The explorer already ranks the missing ingredients by what adding each would open up (explore.py). This
module only repeats its own answer: tick the top-ranked ingredient, ask again, stop when every recipe is
cookable or nothing more can be ticked. It is therefore minimal in the sense the explorer is, which is the
matcher's own: a recipe counts as cookable (MatchResult.can_cook) with up to a third of its lines still
missing and no critical one, so this list is much shorter than "everything every recipe lacks" (the plan's
grocery list). Greedy, not optimal: set cover is NP-hard, and the answer here is a handful of items for a
handful of recipes; each step is shown, so the user sees why each is on the list.

Pure with respect to the pantry: nothing is written, nothing ticked is kept.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, computed_field

from mealsight.db.connection import Database
from mealsight.matching.assumed_available import is_assumed_available
from mealsight.matching.explore import ExploreContext, explore
from mealsight.matching.matcher import build_match_context

MAX_STEPS = 40


class UnlockStep(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    importance: str
    # The recipes this purchase makes cookable that were not already (on top of the earlier steps).
    unlocks: list[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def assumed_available(self) -> bool:
        """Water or ice: not something to buy, however much the matcher counts it (assumed_available.py)."""
        return is_assumed_available(self.name)


class Unlock(BaseModel):
    model_config = ConfigDict(frozen=True)

    steps: list[UnlockStep]
    recipes: int
    cookable_before: int
    cookable_after: int
    # False when MAX_STEPS ran out or an ingredient broke a restriction, so the list opens fewer recipes
    # than all of them.
    complete: bool


async def minimal_unlock(db: Database, context: ExploreContext) -> Unlock:
    match_context = await build_match_context(db)
    ticked: list[str] = []
    steps: list[UnlockStep] = []
    first = await explore(db, context, [], match_context)
    previous = first.cookable_before
    result = first
    while len(steps) < MAX_STEPS and result.considered > len(result.cookable) and result.ingredients:
        top = result.ingredients[0]
        ticked.append(top.name)
        result = await explore(db, context, ticked, match_context)
        names = {r.name for r in result.cookable if r.newly_cookable}
        steps.append(
            UnlockStep(
                name=top.name,
                importance=top.importance,
                unlocks=sorted(names - {n for s in steps for n in s.unlocks}),
            )
        )
        previous = len(result.cookable)
    return Unlock(
        steps=steps,
        recipes=result.considered,
        cookable_before=first.cookable_before,
        cookable_after=previous if steps else first.cookable_before,
        complete=result.considered == len(result.cookable),
    )
