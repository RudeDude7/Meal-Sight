"""build_schedule — the deterministic, greedy day-by-day assignment
algorithm at the heart of multi-day meal planning.

Pure Python: no database access, no MCP calls, no LLM. Every
PlanCandidate handed in is already fully assembled by the orchestration
layer (mealsight.agent.meal_planner) — the one place in this feature
allowed to reach across recipe_engine/pantry_manager/user_intelligence.
This module only ever computes over data already in memory, which is
what makes it independently, cheaply unit-testable (see tests/
test_planning/test_scheduler.py) without a database or an MCP server in
sight.

ALGORITHM: greedy, one day at a time, in day order. At each day, every
still-eligible candidate is scored FRESH — cross-day overlap only means
anything computed incrementally against what earlier days already
committed to, so scores are never memoized across days. The single
highest-scoring eligible candidate is assigned, trackers update, and
the next day repeats against a pool with one fewer candidate.

This is NOT a search over all C(P, days) day combinations — that is the
genuinely exponential approach the task explicitly asked not to build
("do not ask a model to schedule five days" applies just as much to a
brute-force search as to an LLM). The cross-day overlap term this
scheduler optimizes is a real, well-known combinatorial structure: at
each step, prefer whichever remaining choice covers the most of what
still needs to be "paid for" (here, distinct ingredients still needing
purchase) — the same marginal-gain-greedy shape the classic greedy
set-cover heuristic uses, with that heuristic's own well-known property:
provably within a ln(n) factor of the true optimum, not that it FINDS
the optimum. That is an honest, citable bound for what this delivers,
not a claim of exact optimality.

FIXED DAYS (locks) AND OFF DAYS. The caller can hand in `fixed` (day index -> candidate the user chose) and
`off_days` (days with no cooking). The greedy pass does not change shape: it starts from a partially
filled plan.
Before the first open day is scored, every fixed day is pre-committed: its recipe counts as used, its protein
counts toward the cap, the ingredients it will buy count as already committed (so the overlap bonus rewards
sharing with a locked day whether it falls before or after the open one), and the expiring ingredients it uses
are claimed. Open days are then filled in order around them, never repeating the cuisine of an adjacent
planned day (before AND after, since a fixed neighbour may follow). `excluded_recipe_ids` removes recipes
from the open days' pool only, which is how a swap or re-roll avoids handing back what the user just
rejected. An off day is skipped and breaks the adjacency, since nothing is cooked that day. Day indices are
calendar positions and are never renumbered, so index i is always start_date + i days.

COMPLEXITY: let P = len(candidates) (bounded by the orchestration
layer, not this module — see meal_planner.MAX_PLANNING_CANDIDATES),
D = days. Each of the D rounds filters and scores at most P remaining
candidates, and each score is O(1) beyond a small set intersection
bounded by one recipe's own ingredient count (a small constant in
practice, never more than a few dozen). Total: O(D * P) score
evaluations, no recursion, no backtracking — a few hundred cheap
arithmetic operations even at P=60, D=7. All of the real cost in a
meal-plan request is the I/O gathering candidates (match_ingredients
calls, one per candidate) before this function is ever called; this
function itself is effectively instantaneous.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping

from mealsight.pantry.freshness import freshness_bonus, urgency
from mealsight.planning.models import (
    DayAssignment,
    PlanCandidate,
    PlanConstraintsUnsatisfiable,
    ScheduleResult,
)

# --- scoring weights -------------------------------------------------
# Same dominant-term shape as agent/nodes/match_rank.py's own composite
# score (ingredient match dominant, freshness/cuisine layered on top,
# critical-missing an overriding penalty) — this scheduler adds three
# genuinely new terms match_rank never needed: a day-position-decayed
# freshness bonus (so an expiring ingredient's bonus is worth more
# early in the week than late), a cross-day overlap bonus, and a
# repetition penalty already computed by check_repetition (reused, not
# recomputed).
INGREDIENT_MATCH_WEIGHT = 0.5
FRESHNESS_BONUS_WEIGHT = 0.15
CUISINE_PREFERENCE_WEIGHT = 0.1
REPETITION_PENALTY_WEIGHT = 0.1
# Bigger than the maximum possible sum of every positive term below
# (0.5 + 0.15 + 0.1 + 0.2 = 0.95), matching match_rank.py's own
# CRITICAL_MISSING_PENALTY precedent: a critical-ingredient gap must
# always outrank every other signal, never just discourage it.
CRITICAL_MISSING_PENALTY = 1.0
# Rewards a candidate whose to-be-bought ingredients overlap with what
# an earlier day already commits to buying — the direct mechanism
# behind "minimize total distinct ingredients purchased". Scaled by the
# FRACTION of this candidate's own missing ingredients that are shared,
# not the raw count, so a recipe needing one shared item out of one
# ingredient isn't outweighed by a recipe needing one shared item out
# of ten.
OVERLAP_BONUS_WEIGHT = 0.2
# Cross-plan variety (see planning/variety.py): a recipe cooked, recommended or planned recently
# loses up to this much, scaled by how recent. Soft: nothing is ever removed for it. It is waived
# for a dish the user likes, so the per-recipe rating lift is never fought by it. Chosen by
# measurement; see docs/SCOPE_AND_TRADEOFFS.md.
VARIETY_PENALTY_WEIGHT = 0.15


def _usable_expiring(candidate: PlanCandidate, remaining_expiring: set[str], offset_days: int) -> set[str]:
    """The expiring ingredients this candidate would use up on a day `offset_days` after today: still
    unclaimed, and not already past their date by then (when the dates are known)."""
    names = set(candidate.uses_expiring_ingredient_names) & remaining_expiring
    return {
        n
        for n in names
        if candidate.expiring_days_remaining.get(n, offset_days) >= offset_days
        # Food that has already expired earns nothing: the same rule as the recommender (pantry/freshness.py).
        and urgency(candidate.expiring_days_remaining.get(n)) > 0
    }


def _decayed_freshness_bonus(
    candidate: PlanCandidate, usable_expiring: set[str], day_index: int, days: int
) -> float:
    """Front-loads the freshness bonus: day 0 gets the full bonus, the
    last day gets only 1/days of it. This is the direct mechanism
    behind "an expiring ingredient should land early, not on day
    five" — a greedy per-day-in-order pick naturally prefers assigning
    an expiring-ingredient candidate to whichever day it's worth the
    most, which this decay makes the earliest available one.

    How much the items are worth is the recommender's own rule (pantry/freshness.py): each earns an
    urgency from how soon it goes, expired food earns nothing, and more items earn more with diminishing
    returns. Only the weight, FRESHNESS_BONUS_WEIGHT, and this day decay are the planner's."""
    if not usable_expiring:
        return 0.0
    uses = [{"urgency": urgency(candidate.expiring_days_remaining.get(n))} for n in usable_expiring]
    return freshness_bonus(uses, weight=FRESHNESS_BONUS_WEIGHT) * (1 - day_index / days)


def _score(
    candidate: PlanCandidate,
    day_index: int,
    days: int,
    remaining_expiring: set[str],
    committed_missing: set[str],
    enable_overlap_bonus: bool,
    start_offset_days: int = 0,
) -> float:
    usable = _usable_expiring(candidate, remaining_expiring, start_offset_days + day_index)
    score = INGREDIENT_MATCH_WEIGHT * candidate.match_score
    score += _decayed_freshness_bonus(candidate, usable, day_index, days)
    score += CUISINE_PREFERENCE_WEIGHT * candidate.cuisine_score
    score -= REPETITION_PENALTY_WEIGHT * candidate.repetition_score
    score += candidate.rating_adjustment
    if candidate.rating_adjustment <= 0:  # a liked dish is exempt: the rating lift and this must not fight
        score -= VARIETY_PENALTY_WEIGHT * candidate.variety_score
    if candidate.critical_missing:
        score -= CRITICAL_MISSING_PENALTY

    if enable_overlap_bonus:
        missing = set(candidate.missing_ingredient_names)
        if missing:
            shared_fraction = len(missing & committed_missing) / len(missing)
            score += OVERLAP_BONUS_WEIGHT * shared_fraction

    return score


def build_schedule(
    candidates: list[PlanCandidate],
    days: int,
    max_same_protein_per_week: int,
    *,
    enable_overlap_bonus: bool = True,
    fixed: Mapping[int, PlanCandidate] | None = None,
    off_days: Collection[int] = (),
    excluded_recipe_ids: Collection[str] = (),
    start_offset_days: int = 0,
    allow_partial: bool = False,
) -> ScheduleResult:
    """Assigns one candidate per open day, greedily, around any fixed and off days.

        Hard filters, applied in this order, before any candidate is
        scored for a given open day:
          1. Never repeat an exact recipe_id already in the plan (fixed days included) or in
             excluded_recipe_ids.
          2. Never let one protein_type exceed max_same_protein_per_week
             across the whole plan (a genuine hard cap, not a penalty —
             the only way to GUARANTEE it, not just usually achieve it).
             Fixed days count toward the cap; they are never removed for exceeding it.
          3. Never repeat the cuisine of an adjacent planned day (the day before, or a fixed day
             after) — UNLESS
             doing so would leave zero eligible candidates for this day, in
             which case the cuisine-repeat filter alone is relaxed for
             this one day (and DayAssignment.cuisine_repeat_forced records
             it honestly) rather than failing the whole plan over a
             variety preference. Dietary restrictions and the protein cap
             are never relaxed this way — only this one, softer goal is.

    start_offset_days is how many days after today day 0 falls, so an expiring ingredient only counts as
        a use on days it is still good.

    When an open day runs out of eligible candidates even after that one relaxation: with
        allow_partial=False (the default) this raises PlanConstraintsUnsatisfiable naming the day, so a
        caller is never handed a shorter-than-requested plan by accident. With allow_partial=True the
        days that could be filled are returned and the rest are listed in ScheduleResult.unfilled with
        the reason; the caller then says so, loudly.

    enable_overlap_bonus (default True) exists so a caller can measure the cross-day overlap
        optimization's own real effect (see meal_planner.py's own use_overlap_optimization parameter and
        this project's own verification run) by generating the same plan twice and comparing total
        distinct ingredients — never to be turned off in a real user-facing plan.
    """
    fixed = dict(fixed or {})
    off = set(off_days)
    bad = sorted(d for d in {*fixed, *off} if not 0 <= d < days)
    if bad:
        raise ValueError(f"day indices {bad} are outside the {days}-day plan.")
    if fixed.keys() & off:
        raise ValueError(f"days {sorted(fixed.keys() & off)} cannot be both fixed and off.")
    excluded = set(excluded_recipe_ids)

    chosen_by_day: dict[int, PlanCandidate] = dict(fixed)
    used_recipe_ids: set[str] = {c.recipe_id for c in fixed.values()}
    protein_counts: dict[str, int] = {}
    committed_missing: set[str] = set()
    remaining_expiring: set[str] = set()
    for candidate in [*candidates, *fixed.values()]:
        remaining_expiring.update(candidate.uses_expiring_ingredient_names)
    # Pre-commit the fixed days, in order, so open days schedule around what they already settle.
    for day_index in sorted(fixed):
        locked = fixed[day_index]
        if locked.protein_type is not None:
            protein_counts[locked.protein_type] = protein_counts.get(locked.protein_type, 0) + 1
        committed_missing |= set(locked.missing_ingredient_names)
        remaining_expiring -= _usable_expiring(locked, remaining_expiring, start_offset_days + day_index)

    unfilled: list[int] = []
    unfilled_reason: str | None = None
    for day_index in range(days):
        if day_index in off or day_index in fixed:
            continue
        pool = [c for c in candidates if c.recipe_id not in used_recipe_ids and c.recipe_id not in excluded]
        pool = [
            c
            for c in pool
            if c.protein_type is None or protein_counts.get(c.protein_type, 0) < max_same_protein_per_week
        ]

        neighbours = {
            chosen_by_day[d].cuisine
            for d in (day_index - 1, day_index + 1)
            if d in chosen_by_day and chosen_by_day[d].cuisine is not None
        }
        if neighbours:
            no_repeat_pool = [c for c in pool if c.cuisine not in neighbours]
            if no_repeat_pool:
                pool = no_repeat_pool
            # else: relaxed for this day (recorded below), or the pool is already empty (handled next).

        if not pool:
            reason = (
                "no eligible candidate remained (exhausted after dietary filtering, the "
                "protein-variety cap, and available recipe count) — the requested plan cannot "
                "be filled honestly with these constraints."
            )
            if not allow_partial:
                raise PlanConstraintsUnsatisfiable(day_index, reason)
            unfilled.append(day_index)  # the pool only shrinks, so every later open day is unfilled too
            unfilled_reason = reason
            continue

        scored = [
            (
                _score(
                    c,
                    day_index,
                    days,
                    remaining_expiring,
                    committed_missing,
                    enable_overlap_bonus,
                    start_offset_days,
                ),
                c,
            )
            for c in pool
        ]
        # Deterministic tiebreak: highest score wins; ties break on
        # recipe_id ascending, so the same inputs always produce the
        # same plan.
        scored.sort(key=lambda pair: (-pair[0], pair[1].recipe_id))
        chosen = scored[0][1]

        chosen_by_day[day_index] = chosen
        used_recipe_ids.add(chosen.recipe_id)
        if chosen.protein_type is not None:
            protein_counts[chosen.protein_type] = protein_counts.get(chosen.protein_type, 0) + 1
        remaining_expiring -= _usable_expiring(chosen, remaining_expiring, start_offset_days + day_index)
        committed_missing |= set(chosen.missing_ingredient_names)

    return ScheduleResult(
        days=_assignments(chosen_by_day, fixed, start_offset_days),
        unfilled=unfilled,
        unfilled_reason=unfilled_reason,
    )


def _assignments(
    chosen_by_day: Mapping[int, PlanCandidate], fixed: Mapping[int, PlanCandidate], start_offset_days: int
) -> list[DayAssignment]:
    """The per-day report, worked out once over the FINAL plan in day order, so it reads the same whether a
    day was chosen by the scheduler or fixed by the user: what each day shares with EARLIER days, which
    expiring ingredients it is the first to use (and while they are still good), and whether it repeats the
    day before."""
    assigned: list[DayAssignment] = []
    committed: set[str] = set()
    claimed: set[str] = set()
    all_expiring = {n for c in chosen_by_day.values() for n in c.uses_expiring_ingredient_names}
    for day_index in sorted(chosen_by_day):
        candidate = chosen_by_day[day_index]
        missing = set(candidate.missing_ingredient_names)
        uses = _usable_expiring(candidate, all_expiring - claimed, start_offset_days + day_index)
        previous = chosen_by_day.get(day_index - 1)
        assigned.append(
            DayAssignment(
                day_index=day_index,
                recipe_id=candidate.recipe_id,
                name=candidate.name,
                cuisine=candidate.cuisine,
                protein_type=candidate.protein_type,
                match_score=candidate.match_score,
                can_cook=candidate.can_cook,
                uses_expiring_ingredient_names=sorted(uses),
                missing_ingredient_names=sorted(missing),
                shared_missing_ingredient_names=sorted(missing & committed),
                cuisine_repeat_forced=(
                    previous is not None
                    and previous.cuisine is not None
                    and previous.cuisine == candidate.cuisine
                ),
                locked=day_index in fixed,
                matched_ingredient_names=candidate.matched_ingredient_names,
                matched_recipe_names=candidate.matched_recipe_names,
                seen_note=candidate.seen_note if candidate.variety_score > 0 else None,
                covered_ingredients=candidate.covered_ingredients,
                expiring_days_remaining={
                    n: candidate.expiring_days_remaining[n]
                    for n in sorted(uses)
                    if n in candidate.expiring_days_remaining
                },
            )
        )
        committed |= missing
        claimed |= uses
    return assigned
