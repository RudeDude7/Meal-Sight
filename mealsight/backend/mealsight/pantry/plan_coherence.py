"""The rules a grocery plan's JSON keeps, checked where it is written.

A plan-backed grocery list stores, beside its lines, what the user did about the plan's lines: `stocked`
(bought and in the pantry, so the line is off the list), `dismissed` (taken off by hand), `stocked_as` (which
pantry row answered a stocked line) and `answers` (the need each of those answered). Nothing in the database
can say what these mean to each other, so each writer used to keep them coherent by remembering to. This is
the same guarantee the triggers give a pantry row: one definition, applied to every write.

    1. a name is held once in `stocked` and once in `dismissed`
    2. no name is in both: a line is bought OR taken off
    3. a name that is a line on the list is in neither: a bought or removed line is NOT on the list
    4. `stocked_as` names only stocked lines
    5. `answers` names only names that are stocked or dismissed (nothing else has an answer to keep)
    6. a stocked name's answer is a "bought" one and a dismissed name's is a "declined" one

WHAT A BROKEN PLAN DOES. In tests (settings.strict_invariants) the write is REFUSED with IncoherentPlan: the
bug that produced it is the thing to find. Elsewhere it is REPAIRED and logged at error level, because a
refused write in the middle of a sync could leave the page unable to save anything: the stored JSON is made
coherent in the direction that costs the user least (a line that should not be on the list stays on it; an
answer that cannot be trusted is dropped, which falls back to how a name with no answer always behaved), and
the log line names the writer and what was wrong so the cause can be found."""

from __future__ import annotations

from collections.abc import Collection

from mealsight.config.settings import settings
from mealsight.pantry.models import GroceryPlanInfo
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.pantry.plan_coherence")


class IncoherentPlan(RuntimeError):
    """A plan about to be stored breaks its own rules (raised only under settings.strict_invariants)."""


def plan_problems(plan: GroceryPlanInfo, line_names: Collection[str]) -> list[str]:
    """What is wrong with this plan, given the names of the lines on the list it will be stored with."""
    problems: list[str] = []
    for label, names in (("stocked", plan.stocked), ("dismissed", plan.dismissed)):
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            problems.append(f"{label} holds {', '.join(repeated)} more than once")
    stocked, dismissed, lines = set(plan.stocked), set(plan.dismissed), set(line_names)
    if both := sorted(stocked & dismissed):
        problems.append(f"{', '.join(both)} is both stocked and dismissed")
    if on_list := sorted(stocked & lines):
        problems.append(f"{', '.join(on_list)} is stocked but still a line on the list")
    if on_list := sorted(dismissed & lines):
        problems.append(f"{', '.join(on_list)} is dismissed but still a line on the list")
    if orphans := sorted(set(plan.stocked_as) - stocked):
        problems.append(f"stocked_as names {', '.join(orphans)}, which is not stocked")
    if unanswered := sorted(set(plan.answers) - stocked - dismissed):
        problems.append(f"answers names {', '.join(unanswered)}, which is neither stocked nor dismissed")
    for name, answer in plan.answers.items():
        if name in stocked and name not in dismissed and answer.kind != "bought":
            problems.append(f"{name} is stocked but its answer is {answer.kind}")
        if name in dismissed and name not in stocked and answer.kind != "declined":
            problems.append(f"{name} is dismissed but its answer is {answer.kind}")
    return problems


def repaired(plan: GroceryPlanInfo, line_names: Collection[str]) -> GroceryPlanInfo:
    """The plan made coherent. Never invents anything: it only drops names and answers."""
    lines = set(line_names)
    stocked_in, dismissed_in = list(dict.fromkeys(plan.stocked)), list(dict.fromkeys(plan.dismissed))
    # A line that is on the list is neither bought nor taken off. A name both bought and taken off, and not on
    # the list, is bought: the pantry holds it, which is the stronger fact.
    stocked = [n for n in stocked_in if n not in lines]
    dismissed = [n for n in dismissed_in if n not in lines and n not in stocked]
    answers = {
        n: a
        for n, a in plan.answers.items()
        if (n in stocked and a.kind == "bought") or (n in dismissed and a.kind == "declined")
    }
    return plan.model_copy(
        update={
            "stocked": stocked,
            "dismissed": dismissed,
            "stocked_as": {n: v for n, v in plan.stocked_as.items() if n in stocked},
            "answers": answers,
        }
    )


def coherent_plan(plan: GroceryPlanInfo, line_names: Collection[str], where: str) -> GroceryPlanInfo:
    """The plan to store: as it is when it is coherent. Otherwise refused (strict) or repaired and logged."""
    problems = plan_problems(plan, line_names)
    if not problems:
        return plan
    if settings.strict_invariants:
        raise IncoherentPlan(f"{where}: {'; '.join(problems)}")
    fixed = repaired(plan, line_names)
    logger.error("grocery_plan_incoherent_repaired", where=where, plan_id=plan.plan_id, problems=problems)
    return fixed
