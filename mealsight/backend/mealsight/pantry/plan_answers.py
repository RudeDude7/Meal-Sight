"""When a plan line's answer stops applying: what the user did about it, and the need it answered.

A user can answer a plan line two ways: BUY it ("bought": it is in the pantry, so the line leaves the
list) or TAKE IT OFF ("declined": the list no longer shows it). Either answers the need as it stood, not
whatever the plan comes to need later. One rule decides, for both kinds, whether the answer still
applies; `reconcile_plan_list` then treats the names that survive exactly as it always has.

    A record lapses when the need materially changes:
      * the line left the plan and came back (it is a new need), or
      * a DECLINED line's need grew (the user said no to less), or
      * a BOUGHT line is no longer covered: the pantry no longer holds what answered it, or holds less than
        the plan needs.

WHAT "LESS THAN THE PLAN NEEDS" MEANS depends on when the sections were worked out. A line's quantity is
what is needed BEYOND the pantry as of that evaluation. If the evaluation is newer than the purchase,
the pantry was already counted: the line being there with a real quantity means it is still needed, and
the quantity is the plan's own. If it is older, or its time is unknown (an old client, a test), the
sections do not know about the purchase: the line is compared with what the pantry holds now, and comes
back with the shortfall. Unknown counts as older on purpose: overstating a need costs a purchase,
understating it costs a meal.

WHAT IS NOISE. A shortfall below the grid step (0.01 g or ml; 1/16 for a count, the cook's own
exhausted-below figure) never brings a line back.

WHAT CANNOT BE COMPARED falls back to the older rule, never to guesswork: a line with no quantity, or
one the pantry row cannot be measured against, stays answered while the pantry row exists (bought), or
until it leaves the plan and returns (declined). A name with no record at all, written before records
existed, behaves as it always did.

Pure apart from reading the pantry once."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from mealsight.db import get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.specificity import find_full_specificity_match
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import AMOUNT_GRID, snap_amount, to_package_amount, unit_kind
from mealsight.pantry.deduction import package_draw
from mealsight.pantry.models import (
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    PlanAnswer,
)
from mealsight.pantry.quantity_display import describe_amount, describe_quantities
from mealsight.pantry.unit_compat import COUNT_EXHAUSTED_BELOW, is_discrete, units_comparable

_TOLERANCE = 1e-9


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _after(later: str | None, earlier: str | None) -> bool:
    """True only when both times are known and the first is strictly later."""
    if not later or not earlier:
        return False
    try:
        return datetime.fromisoformat(later) > datetime.fromisoformat(earlier)
    except ValueError:
        return False


def is_real(amount: float, unit: str | None) -> bool:
    """An amount at or above the grid step: below it is noise (0.01 g or ml; 1/16 of a count)."""
    if is_discrete(unit):
        return amount >= COUNT_EXHAUSTED_BELOW - _TOLERANCE
    return snap_amount(amount) >= AMOUNT_GRID - _TOLERANCE


def _difference_is_real(more: float, less: float, unit: str | None) -> bool:
    if is_discrete(unit):
        return more - less >= COUNT_EXHAUSTED_BELOW - _TOLERANCE
    return snap_amount(more) - snap_amount(less) >= AMOUNT_GRID - _TOLERANCE


def need_of(sections: Sequence[GroceryListSection], name: str) -> list[GroceryQuantity] | None:
    """The quantities the plan asks for this line now, or None when the line is not in the plan."""
    for section in sections:
        for item in section.items:
            if item.name == name:
                return list(item.quantities)
    return None


def grew(old: Sequence[GroceryQuantity], new: Sequence[GroceryQuantity]) -> bool:
    """Does the plan ask for MORE than it did? Unit by unit (2 cloves and 1 head are not comparable); an
    amount where there was none ("some") counts as more."""
    old_numbers = [q for q in old if q.quantity is not None]
    for q in new:
        if q.quantity is None:
            continue
        if not old_numbers:
            return True
        for o in old_numbers:
            assert o.quantity is not None
            if units_comparable(o.unit, q.unit) and _difference_is_real(q.quantity, o.quantity, q.unit):
                return True
    return False


def shortfall(
    row: Mapping[str, Any], quantity: float, unit: str | None, name: str
) -> tuple[float, float] | None:
    """(how much of `quantity` the row does not cover, the whole need), both in the row's own measure, or None
    when this need cannot be measured against this row."""
    if row["package_amount"] is not None and row["remaining_amount"] is not None:
        package_unit = str(row["package_unit"])
        held = float(row["remaining_amount"])
        converted = to_package_amount(quantity, unit)
        if unit_kind(unit) is not None and converted is not None and converted[1] == package_unit:
            needed = converted[0]
        else:
            draw = package_draw(quantity, unit, name, package_unit)
            if draw is None:
                return None
            needed = draw.amount
        return needed - held, needed
    if row["quantity"] is not None and units_comparable(unit, row["unit"]):
        return quantity - float(row["quantity"]), quantity
    return None


@dataclass(frozen=True)
class Surviving:
    """The answers that still apply, the sections to reconcile (a line that comes back after a partial
    purchase carries what is still needed), and the names whose answers lapsed."""

    stocked: list[str]
    dismissed: list[str]
    answers: dict[str, PlanAnswer]
    sections: list[GroceryListSection]
    lapsed: list[str] = field(default_factory=list)
    # The lapsed bought lines that come back with only what is still short: the rest of a purchase.
    remainder: list[str] = field(default_factory=list)


async def _pantry_rows(pantry_db: Database, synonyms: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    rows = await pantry_db.fetch_all("SELECT * FROM pantry")
    return {resolve_canonical(normalize_ingredient(str(r["name"])), synonyms): dict(r) for r in rows}


def _row_for(
    plan: GroceryPlanInfo, name: str, rows: Mapping[str, dict[str, Any]], synonyms: Mapping[str, str]
) -> dict[str, Any] | None:
    answer = resolve_canonical(normalize_ingredient(plan.stocked_as.get(name, name)), synonyms)
    if answer in rows:
        return rows[answer]
    matched = find_full_specificity_match(answer, frozenset(rows))
    return rows[matched] if matched is not None else None


def _bought(
    name: str,
    need: Sequence[GroceryQuantity],
    answer: PlanAnswer,
    row: Mapping[str, Any],
    evaluated_at: str | None,
) -> list[GroceryQuantity] | None:
    """None when the purchase still answers the need; otherwise the quantities the line comes back with."""
    if answer.left_plan:
        return list(need)
    numbers = [q for q in need if q.quantity is not None]
    if not numbers:
        return None  # nothing to compare: the pantry holding it is the answer
    fresh = _after(evaluated_at, answer.at)
    back: list[GroceryQuantity] = []
    lapse = False
    for q in need:
        if q.quantity is None:
            back.append(q)
        elif fresh:  # the pantry was already counted: a real quantity here is what is still needed
            if is_real(q.quantity, q.unit):
                lapse = True
                back.append(q)
        else:
            measured = shortfall(row, q.quantity, q.unit, name)
            if measured is None:
                back.append(q)  # cannot be compared: leave it as the plan says
                continue
            short, needed = measured
            step_unit = str(row["package_unit"]) if row["package_amount"] is not None else q.unit
            if short > 0 and is_real(short, step_unit):
                lapse = True
                back.append(q.model_copy(update={"quantity": snap_amount(q.quantity * short / needed)}))
    return back if lapse else None


async def surviving_answers(
    plan: GroceryPlanInfo,
    sections: Sequence[GroceryListSection],
    pantry_db: Database,
    evaluated_at: str | None,
) -> Surviving:
    """Decides, once, which of the plan's `stocked` and `dismissed` names still answer the plan's need."""
    synonyms = await load_synonym_map(get_recipe_db())
    rows = await _pantry_rows(pantry_db, synonyms) if plan.stocked else {}
    answers = dict(plan.answers)
    stocked: list[str] = []
    dismissed: list[str] = []
    lapsed: list[str] = []
    comes_back: dict[str, list[GroceryQuantity]] = {}

    for name in plan.stocked:
        row = _row_for(plan, name, rows, synonyms)
        if row is None:  # what answered it is gone
            lapsed.append(name)
            continue
        need = need_of(sections, name)
        answer = answers.get(name)
        if need is None or answer is None:  # not in the plan now, or recorded before records existed
            stocked.append(name)
            continue
        back = _bought(name, need, answer, row, evaluated_at)
        if back is None:
            stocked.append(name)
        else:
            lapsed.append(name)
            comes_back[name] = back

    for name in plan.dismissed:
        need = need_of(sections, name)
        answer = answers.get(name)
        if answer is None:  # recorded before records existed: it stays off, as it always did
            dismissed.append(name)
        elif need is None:  # off the plan now: when it returns, that is a new need
            dismissed.append(name)
            answers[name] = answer.model_copy(update={"left_plan": True})
        elif answer.left_plan or grew(answer.need, need):
            lapsed.append(name)
        else:
            dismissed.append(name)

    for name in lapsed:
        answers.pop(name, None)
    return Surviving(
        stocked,
        dismissed,
        answers,
        _with_quantities(sections, comes_back, synonyms),
        lapsed,
        sorted(comes_back),
    )


def _with_quantities(
    sections: Sequence[GroceryListSection],
    changed: Mapping[str, Sequence[GroceryQuantity]],
    synonyms: Mapping[str, str],
) -> list[GroceryListSection]:
    if not changed:
        return list(sections)

    def rewrite(item: GroceryListItem) -> GroceryListItem:
        quantities = changed.get(item.name)
        if quantities is None or list(quantities) == list(item.quantities):
            return item
        pairs = [(q.quantity, q.unit) for q in quantities]
        return item.model_copy(
            update={
                "quantities": list(quantities),
                "quantity_text": describe_quantities(item.name, pairs, synonyms),
                "amount_text": describe_amount(item.name, pairs, synonyms),
            }
        )

    return [GroceryListSection(section=s.section, items=[rewrite(i) for i in s.items]) for s in sections]


def record(
    plan: GroceryPlanInfo, needs: Mapping[str, Sequence[GroceryQuantity]], kind: str
) -> GroceryPlanInfo:
    """The plan with an answer recorded for each name: what the line needed when the user answered it."""
    when = now_iso()
    added = {
        name: PlanAnswer(
            kind="bought" if kind == "bought" else "declined",
            need=list(quantities),
            at=when,
            evaluated_at=plan.evaluated_at,
        )
        for name, quantities in needs.items()
    }
    return plan.model_copy(update={"answers": {**plan.answers, **added}})


def forget(plan: GroceryPlanInfo, names: Sequence[str]) -> GroceryPlanInfo:
    """The plan without the answers recorded for these names (the user put them back, or re-added them)."""
    if not any(n in plan.answers for n in names):
        return plan
    return plan.model_copy(update={"answers": {n: a for n, a in plan.answers.items() if n not in set(names)}})
