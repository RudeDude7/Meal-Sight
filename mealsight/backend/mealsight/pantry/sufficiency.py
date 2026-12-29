"""Is there ENOUGH of what the pantry has? A display signal, computed after matching. It never gates
anything.

The matcher decides whether an ingredient is PRESENT. It cannot say that one egg does not cover a
recipe that calls for three. This module takes a finished match, the recipe's own lines and the
pantry's rows, and reports, for every line the pantry matched, one of:

    sufficient   the pantry holds at least what cooking would take off it
    short        it holds less ("Eggs: have 1 of 3")
    not_checked  it cannot be said: the pantry counts it in containers with no amount entered ("1 jar"), the
                 recipe gives no amount, or the two are counted in things that do not compare

THE QUANTITIES ARE THE DEDUCTION'S. A recipe shown as sufficient must not come up short when cooked,
so this uses the same arithmetic POST /api/cook uses: the same scale factor (servings made over the
recipe's base), an indivisible item (an egg, a can, a tin, a packet, a stock cube) rounded UP to a whole
one and anything else exact, a packaged item with a stated amount converted to g or ml with the same
conversions (pantry.deduction.package_draw) and compared with what is left, and the same rule
for when two units can be subtracted at all (pantry.unit_compat). Where the deduction would skip a
line (a unit mismatch, no density), this says "not checked" and does not guess. "Short" is exactly
"the deduction would clamp and report a shortfall".

IT DOES NOT CHANGE can_cook, THE SCORE, OR ANY THRESHOLD. Only about a fifth of lines can be checked
on a pantry where nobody has entered container amounts (18% on the demo fixture, measured 2026-12-29), so
blocking the measurably short recipe while a dozen unmeasurable ones pass would be arbitrary. The user is
shown what is known and what is not, and judges.

Pure: no database, no model, no network.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.specificity import find_full_specificity_match
from mealsight.pantry.count_text import count_text
from mealsight.pantry.deduction import Stated, amount_to_deduct, package_draw, scale_factor, stated_of
from mealsight.pantry.unit_compat import is_discrete, units_comparable

Status = Literal["sufficient", "short", "not_checked"]


class LineCheck(BaseModel):
    """One matched recipe line, checked."""

    model_config = ConfigDict(frozen=True)

    name: str
    importance: str
    status: Status
    need: float | None = None
    have: float | None = None
    unit: str | None = None
    # status "short": "Eggs: have 1 of 3". status "not_checked": why, in a few words.
    note: str | None = None
    # What the recipe says, when the amount above is the next whole one up because the line is not divided
    # (half an egg needs one egg). None for everything else.
    exact_need: float | None = None
    # True when `need` rests on a typical size (one onion = 110 g), not on a measure the recipe gave.
    approximate: bool = False
    # Which pantry row and which of its figures the check read; for the running balance across a plan
    # (pantry.depletion), not part of what the page is sent.
    row: str | None = Field(default=None, exclude=True)
    basis: Literal["package", "quantity"] | None = Field(default=None, exclude=True)


class Sufficiency(BaseModel):
    """What was checked for one recipe at one serving count."""

    model_config = ConfigDict(frozen=True)

    servings: int
    checked_count: int
    not_checked_count: int
    short: list[LineCheck]
    not_checked: list[LineCheck]
    # Every line that could be checked (sufficient or short), in recipe order; not sent to the page.
    checked: list[LineCheck] = Field(default_factory=list, exclude=True)


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}".rstrip("0").rstrip(".")


def _have_of(have: float, need: float, unit: str | None) -> str:
    suffix = f" {unit}" if unit else ""
    # A count (no unit shown) reads in eighths, like the recipe: "have 1/4 of 1/2", not "0.2 of 0.5".
    say = count_text if not unit else _number
    return f"have {say(have)}{suffix} of {say(need)}{suffix}"


def _row_for(canonical: str, rows: Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any] | None:
    if canonical in rows:
        return rows[canonical]
    specific = find_full_specificity_match(canonical, frozenset(rows))
    return rows.get(specific) if specific else None


def _check_one(
    display: str,
    importance: str,
    quantity: float | None,
    unit: str | None,
    canonical: str,
    row: Mapping[str, Any],
    factor: float,
    text: str = "",
    stated: Stated | None = None,
) -> LineCheck:
    def not_checked(why: str) -> LineCheck:
        return LineCheck(name=display, importance=importance, status="not_checked", note=why)

    if quantity is None:
        return not_checked("the recipe gives no amount")
    # The one definition of what a line takes (pantry.deduction), shared with the cook: a count line that is
    # not divided (an egg, a tin) needs the next whole one up, everything else exactly what the recipe says.
    amount = amount_to_deduct(quantity, factor, canonical=canonical, raw_name=display, unit=unit)
    needed = amount.exact

    package_amount, package_unit, remaining = (
        row.get("package_amount"),
        row.get("package_unit"),
        row.get("remaining_amount"),
    )
    if package_amount is not None and remaining is not None and package_unit in ("g", "ml"):
        # A packaged item with a stated amount: what cooking would draw, converted exactly as the cook does.
        # The same conversion the cook makes (pantry.deduction.package_draw), typical sizes included.
        draw = package_draw(amount.amount, unit, canonical, package_unit, text=text, stated=stated)
        if draw is None:
            return not_checked("its amount cannot be converted to the recipe's unit")
        drawn = round(draw.amount, 2)
        have = float(remaining)
        status: Status = "sufficient" if have >= drawn else "short"
        note = _have_of(have, drawn, package_unit) if status == "short" else None
        return LineCheck(
            name=display,
            importance=importance,
            status=status,
            need=drawn,
            have=have,
            unit=package_unit,
            approximate=draw.approximate,
            note=f"{display}: {note}" if note else None,
            row=str(row.get("name")),
            basis="package",
        )

    held = row.get("quantity")
    if held is None:
        return not_checked("no quantity is recorded in the pantry")
    if not units_comparable(unit, row.get("unit")):
        pantry_unit = row.get("unit")
        if pantry_unit and not is_discrete(pantry_unit):
            return not_checked(f"the pantry holds it as {_number(held)} {pantry_unit} with no amount entered")
        return not_checked("the pantry and the recipe count it in different things")
    needed = amount.amount
    have = float(held)  # a countable line is checked at the amount the cook will take off
    short = have < needed
    shown_unit = None if is_discrete(unit) else row.get("unit")
    why = f", the recipe needs {count_text(amount.exact)} and it is not split" if amount.rounded_up else ""
    return LineCheck(
        name=display,
        importance=importance,
        status="short" if short else "sufficient",
        need=needed,
        have=have,
        unit=shown_unit,
        exact_need=amount.exact if amount.rounded_up else None,
        note=f"{display}: {_have_of(have, needed, shown_unit)}{why}" if short else None,
        row=str(row.get("name")),
        basis="quantity",
    )


def check_sufficiency(
    recipe_lines: Sequence[Mapping[str, Any]],
    matched_items: Sequence[Mapping[str, Any]],
    pantry_rows: Sequence[Mapping[str, Any]],
    *,
    servings: int,
    servings_base: int | float | None,
) -> Sufficiency:
    """Check every line the pantry matched, at `servings`.

    recipe_lines are the recipe's own lines (name, quantity, unit, importance). matched_items are the
        match's matched items (name = canonical, recipe_name = the recipe's own spelling when known).
        pantry_rows are the pantry's rows (name, quantity, unit, and package_amount / package_unit /
        remaining_amount when tracked). A matched line that has no pantry row (it was matched by a
        ticked, hypothetical ingredient) is not counted: there is nothing in the pantry to check.
    """
    factor = scale_factor(servings, servings_base)
    rows = {str(r["name"]): r for r in pantry_rows if r.get("name")}
    by_line: dict[str, Mapping[str, Any]] = {}
    for line in recipe_lines:
        if line.get("name"):
            by_line[normalize_ingredient(str(line["name"]))] = (
                line  # last wins, as the deduction's index does
            )
    short: list[LineCheck] = []
    not_checked: list[LineCheck] = []
    checked = 0
    checked_lines: list[LineCheck] = []
    for item in matched_items:
        canonical = str(item.get("name") or "")
        raw_name = str(item.get("recipe_name") or "")
        found = by_line.get(normalize_ingredient(raw_name)) if raw_name else None
        if found is None:
            found = by_line.get(normalize_ingredient(canonical))
        row = _row_for(canonical, rows)
        if found is None or row is None:
            continue
        line = found
        display = str(line["name"])
        result = _check_one(
            display,
            str(line.get("importance") or item.get("importance") or "important"),
            line.get("quantity"),
            line.get("unit"),
            canonical,
            row,
            factor,
            f"{display} {line.get('raw_measure') or ''}",
            stated_of(line),
        )
        if result.status == "not_checked":
            not_checked.append(result)
        else:
            checked += 1
            checked_lines.append(result)
            if result.status == "short":
                short.append(result)
    return Sufficiency(
        servings=servings,
        checked_count=checked,
        not_checked_count=len(not_checked),
        short=short,
        not_checked=not_checked,
        checked=checked_lines,
    )
