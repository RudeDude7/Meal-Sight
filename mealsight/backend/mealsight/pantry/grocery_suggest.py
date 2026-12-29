"""What the pantry says the user will need to buy, and buying it into the pantry from the list.

SUGGESTIONS. One list, one entry per pantry item, however many reasons it has:
  - running low: a container at or under LOW_FULLNESS (the fullness bar's red end). Only items with a
    container amount can be measured; for the rest there is no "low" signal, and none is invented.
  - expired / expiring: days_remaining at or under the expiring threshold, the one the Pantry page uses.
An item already on the list (ticked or not) is not suggested, and neither is one the user dismissed. A
dismissal lasts while the item still qualifies and is dropped the moment it does not, so an item that is
bought, used and runs low again is offered afresh, and one that stays low is never offered twice.

STOCKING. A ticked line can be added to the pantry through the same path every other add uses
(mealsight.pantry.capture.confirm_items): it adds to what is there, refuses to mix units that do not match,
and reports each item on its own. The line is then marked `stocked` so it is not offered again; two clicks
at once cannot add it twice, because the whole thing runs under the grocery write lock.

WHAT A PURCHASE RECORDS. On a plan's list the line's name goes into `plan.stocked`, the pantry row that
answered it into `plan.stocked_as` (a line bought under another name), and the need it answered into
`plan.answers` (pantry.plan_answers). The next plan sync then decides whether the purchase still covers the
need: it lapses when the row is gone, or holds less than the plan needs (compared to the 0.01 grid, 1/16 for
counts), and the line comes back with the shortfall. Marking a line bought from a photo
(`mark_lines_bought`) records the same. A line that is already gone is a no-op, reported in `skipped`, not
an error: on a plan's list because `plan.stocked` names it, on a list with no plan (which keeps no record)
because the pantry already holds it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

from mealsight.config.settings import settings
from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import LOW_FULLNESS
from mealsight.pantry.capture import ConfirmItem, ConfirmResult, confirm_items
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import get_grocery_list, list_write_lock
from mealsight.pantry.grocery_dismissals import record_dismissals
from mealsight.pantry.grocery_edit import _all_items, _write
from mealsight.pantry.models import (
    GroceryList,
    GrocerySuggestion,
    PantryItem,
    SuggestionReason,
)
from mealsight.pantry.plan_answers import record
from mealsight.pantry.query import get_pantry
from mealsight.utils.vision_uncertainty import analyse_vision_name

_RANK = {"expired": 0, "low": 1, "expiring": 2}


def _amount(value: float, unit: str) -> str:
    return f"{value:.0f} {unit}" if value >= 10 else f"{value:.1f} {unit}".replace(".0 ", " ")


def _reasons(item: PantryItem, threshold_days: int) -> list[SuggestionReason]:
    found: list[SuggestionReason] = []
    if (
        item.fullness is not None
        and item.fullness <= LOW_FULLNESS
        and item.remaining_amount is not None
        and item.package_amount is not None
        and item.package_unit
    ):
        total = item.package_amount * (item.quantity or 1)
        found.append(
            SuggestionReason(
                kind="low",
                text=f"running low: {round(item.fullness * 100)}% left "
                f"({_amount(item.remaining_amount, item.package_unit)} "
                f"of {_amount(total, item.package_unit)})",
            )
        )
    days = item.days_remaining
    if days is not None and days <= threshold_days:
        if days < 0:
            ago = -days
            found.append(
                SuggestionReason(kind="expired", text=f"past its date by {ago} day{'s' if ago != 1 else ''}")
            )
        elif days == 0:
            found.append(SuggestionReason(kind="expiring", text="expires today"))
        else:
            found.append(
                SuggestionReason(kind="expiring", text=f"expires in {days} day{'s' if days != 1 else ''}")
            )
    return found


async def grocery_suggestions(
    pantry_db: Database | None = None,
    timezone: str | None = None,
    today: date | None = None,
) -> list[GrocerySuggestion]:
    """The pantry items worth buying again, one entry each, minus what is already on the list or dismissed.

    Also drops the dismissals of items that no longer qualify (that is what lets them be offered again later).
    """
    db = pantry_db or get_pantry_db()
    items = await get_pantry(freshness_filter="all", pantry_db=db, timezone=timezone, today=today)
    flagged = {
        item.name: reasons
        for item in items
        # A name vision hedged about ("meat likely pork") is not something to put on a shopping list.
        if not (item.vision_uncertain or analyse_vision_name(item.name).uncertain)
        and (reasons := _reasons(item, settings.expiring_soon_days))
    }
    async with list_write_lock():
        rows = await db.fetch_all("SELECT name FROM grocery_dismissed")
        dismissed = {row["name"] for row in rows}
        for name in dismissed - flagged.keys():
            await db.execute("DELETE FROM grocery_dismissed WHERE name = ?", (name,))
        current = await get_grocery_list(pantry_db=db)
    on_list = {i.name for i in _all_items(current)} if current else set()
    out = [
        GrocerySuggestion(name=name, reasons=sorted(reasons, key=lambda r: _RANK[r.kind]))
        for name, reasons in flagged.items()
        if name not in on_list and name not in dismissed
    ]
    return sorted(out, key=lambda s: (_RANK[s.reasons[0].kind], s.name))


async def dismiss_suggestions(
    names: Sequence[str],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> int:
    """Records "not now" for these items. Returns how many were recorded."""
    db = pantry_db or get_pantry_db()
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())
    cleaned = {resolve_canonical(normalize_ingredient(n), synonyms) for n in names}
    cleaned.discard("")
    async with list_write_lock():
        return await record_dismissals(db, cleaned)


async def _in_pantry(db: Database, line: str, item: ConfirmItem, synonyms: Mapping[str, str]) -> bool:
    """Does the pantry already hold what this item answers: a row for the line, or for the item as named?"""
    names = {line, resolve_canonical(normalize_ingredient(item.name), synonyms)}
    for name in names:
        if await db.fetch_one("SELECT 1 FROM pantry WHERE name = ?", (name,)) is not None:
            return True
    return False


async def stock_grocery_items(
    list_id: int,
    items: Sequence[ConfirmItem],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
    timezone: str | None = None,
) -> tuple[GroceryList, ConfirmResult, list[str]]:
    """Adds what was bought to the pantry, and takes those lines off the list.

    Every item goes through confirm_items, the one add path: a name the pantry holds gets the quantity
    added, a unit that does not match what the pantry counts it in is refused for that item alone, and
    nothing is converted. Only items that were written leave the list: once something is in the pantry it is
    no longer something to buy. On a plan's list the name is remembered (`plan.stocked`), so editing the plan
    does not bring back, as if new, a line the pantry already covers. A line already stocked (or already
    taken off the list that way) is skipped and named, so a double click cannot add twice. Returns the
    list, the per-item outcomes, and the skipped names.
    """
    db = pantry_db or get_pantry_db()
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())
    async with list_write_lock():
        current = await get_grocery_list(list_id=list_id, pantry_db=db)
        if current is None:
            raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
        lines = {i.name: i for i in _all_items(current)}
        todo: list[ConfirmItem] = []
        skipped: list[str] = []
        line_of_item: dict[str, str] = {}  # the item's own name -> the line it answers
        for item in items:
            canonical = resolve_canonical(normalize_ingredient(item.grocery_line or item.name), synonyms)
            line = lines.get(canonical)
            if line is None and current.plan is not None and canonical in current.plan.stocked:
                skipped.append(canonical)  # already added, and its line already gone
            elif line is None and current.plan is None and await _in_pantry(db, canonical, item, synonyms):
                # A list with no plan keeps no record of what was bought. A line that is gone while the pantry
                # holds it was added by an earlier click (this one is stale): nothing to do, not a failure.
                skipped.append(canonical)
            elif line is None:
                raise PantryEditError("not_found", f"{item.name} is not on this list.", "name")
            elif line.stocked:
                skipped.append(line.name)
            else:
                todo.append(item)
                line_of_item[item.name] = line.name
        result = await confirm_items(todo, pantry_db=db, synonym_map=synonyms, timezone=timezone)
        # The lines that were answered: by the line each item was bought for, which is the item's own name
        # unless the user bought it as something else.
        written = {
            line_of_item.get(o.name, resolve_canonical(normalize_ingredient(o.name), synonyms))
            for o in result.outcomes
            if o.status != "failed"
        }
        updated = [line for line in _all_items(current) if line.name not in written]
        plan = current.plan
        if plan is not None and written:
            # Which pantry row answered each line, so the line comes back if that row goes (see
            # grocery.stocked_still_held).
            answered_by = {
                line_of_item.get(
                    o.name, resolve_canonical(normalize_ingredient(o.name), synonyms)
                ): resolve_canonical(normalize_ingredient(o.stored_name or o.name), synonyms)
                for o in result.outcomes
                if o.status != "failed"
            }
            plan = plan.model_copy(
                update={
                    "stocked": [*dict.fromkeys([*plan.stocked, *sorted(written)])],
                    "stocked_as": {**plan.stocked_as, **answered_by},
                }
            )
            # The need this purchase answered, so a later sync can tell when it no longer does.
            plan = record(plan, {n: lines[n].quantities for n in written if n in lines}, "bought")
        saved = await _write(db, current, updated, plan)
    return saved, result, skipped


async def match_list_lines(
    list_id: int,
    names: Sequence[str],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> list[dict[str, str | None]]:
    """Read only: for each name, the line on this list it matches (by the one canonical name every add path
    uses), or None. {"name": as given, "line": the line's name or None, "quantity_text": its amount or None}.
    Used by the photo review on the Grocery page, which asks before it marks anything bought."""
    db = pantry_db or get_pantry_db()
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())
    current = await get_grocery_list(list_id=list_id, pantry_db=db)
    if current is None:
        raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
    lines = {i.name: i for i in _all_items(current)}
    out: list[dict[str, str | None]] = []
    for name in names:
        line = lines.get(resolve_canonical(normalize_ingredient(name), synonyms))
        out.append(
            {
                "name": name,
                "line": line.name if line else None,
                "quantity_text": (line.quantity_text if line else None),
            }
        )
    return out


async def mark_lines_bought(
    list_id: int,
    names: Sequence[str],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> tuple[GroceryList, list[str], list[str]]:
    """Takes lines off the list as BOUGHT, without touching the pantry (the items are already in it, from a
    photo). Only ever done at the user's say-so: photographing something never clears a line by itself.
    Same effect on the list as stocking (the line leaves, a plan remembers it was bought so editing the plan
    does not bring it back), and nothing else. Returns the list, the lines marked, and the names not on the
    list."""
    db = pantry_db or get_pantry_db()
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())
    async with list_write_lock():
        current = await get_grocery_list(list_id=list_id, pantry_db=db)
        if current is None:
            raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
        lines = {i.name: i for i in _all_items(current)}
        bought: list[str] = []
        missing: list[str] = []
        for name in names:
            canonical = resolve_canonical(normalize_ingredient(name), synonyms)
            if canonical in lines and canonical not in bought:
                bought.append(canonical)
            elif canonical not in lines:
                missing.append(name)
        updated = [line for line in _all_items(current) if line.name not in bought]
        plan = current.plan
        if plan is not None and bought:
            plan = plan.model_copy(update={"stocked": [*dict.fromkeys([*plan.stocked, *sorted(bought)])]})
            plan = record(plan, {n: lines[n].quantities for n in bought}, "bought")
        saved = await _write(db, current, updated, plan) if bought else current
    return saved, bought, missing
