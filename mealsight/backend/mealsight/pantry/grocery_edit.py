"""Changing the active grocery list by hand: add a line, edit one, remove some, put them back.

Every function here reads the list's JSON, changes it and writes it back, so each runs under the same lock the
tick and the plan sync take (mealsight.pantry.grocery.list_write_lock). Two of them at once (a tick while a
line is being edited, two quick removals, a plan edit during an undo) would otherwise each start from the same
stored list and the second write would undo the first.

A line the user adds or edits is `manual`: it is theirs, and survives a plan replacing or editing the list. A
generated line the user removes is remembered in the plan's `dismissed` names, so editing the plan does not
bring it back; restoring it (undo) or adding it again takes it off that list.

A REMOVAL ANSWERS A NEED. Removing a generated line records a "declined" answer beside the dismissal: the
quantities the line needed at that moment (pantry.plan_answers). On the next plan sync the dismissal stops
applying if the plan's need for that line grew, or if the line left the plan and came back, so a line
removed once is not shut out of the plan for good. Which lines are dismissed at all: a hand-typed line never
is (removing it says nothing about the plan), a line only a kept recommendation put there is not (it answers
the recommendation, not the plan), and a kept line the plan ALSO needs is (the user sees one line, and
removing it declines the need they can see). Restoring a removal, adding the line again, or renaming it
forgets the answer.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.category import resolve_category
from mealsight.pantry.deduction import whole_only_problem
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import (
    CATEGORY_TO_SECTION,
    get_grocery_list,
    list_write_lock,
    sort_sections,
)
from mealsight.pantry.grocery_dismissals import record_dismissals
from mealsight.pantry.grocery_retention import prune_superseded_lists
from mealsight.pantry.limits import quantity_problem
from mealsight.pantry.models import GroceryList, GroceryListItem, GroceryPlanInfo, GroceryQuantity
from mealsight.pantry.plan_answers import forget, record
from mealsight.pantry.plan_coherence import coherent_plan
from mealsight.pantry.quantity_display import describe_amount, describe_quantities
from mealsight.pantry.shelf_life import ShelfLifeEntry, load_shelf_life_map
from mealsight.utils.names import clean_name

MAX_NAME_LENGTH = 80
MAX_UNIT_LENGTH = 20
# One list is one shopping trip; this is a guard against a runaway client, not a limit anyone should meet.
MAX_LIST_ITEMS = 300


def _needed_by_plan(item: GroceryListItem, plan: GroceryPlanInfo) -> bool:
    """Does the plan itself need this ingredient? A plan line names the plan's days (`needed_on`) and its
    recipes (`needed_for`); a line only a kept recommendation put there names that recommendation's recipe."""
    return bool(item.needed_on) or any(recipe in plan.recipes for recipe in item.needed_for)


def _all_items(grocery_list: GroceryList) -> list[GroceryListItem]:
    return [item for section in grocery_list.sections for item in section.items]


def _clean_amount(quantity: Any, unit: Any) -> tuple[float | None, str | None]:
    if quantity is not None:
        if isinstance(quantity, bool) or not isinstance(quantity, (int, float)):
            raise PantryEditError("invalid", "The quantity must be a number.", "quantity")
        if not math.isfinite(quantity) or quantity <= 0:
            raise PantryEditError(
                "invalid",
                "The quantity must be more than 0. Leave it blank if you don't know it.",
                "quantity",
            )
        if problem := quantity_problem(float(quantity)):
            raise PantryEditError("invalid", problem, "quantity")
    cleaned_unit: str | None = None
    if unit is not None:
        if not isinstance(unit, str):
            raise PantryEditError("invalid", "The unit must be text.", "unit")
        cleaned_unit = " ".join(unit.split()).lower() or None
        if cleaned_unit is not None and len(cleaned_unit) > MAX_UNIT_LENGTH:
            raise PantryEditError("invalid", f"Keep the unit under {MAX_UNIT_LENGTH} characters.", "unit")
    return (float(quantity) if quantity is not None else None), cleaned_unit


def _canonical(name: str, synonyms: Mapping[str, str]) -> str:
    text = clean_name(name)
    if not text:
        raise PantryEditError("invalid", "Give the item a name.", "name")
    if len(text) > MAX_NAME_LENGTH:
        raise PantryEditError("invalid", f"Keep the name under {MAX_NAME_LENGTH} characters.", "name")
    canonical = resolve_canonical(normalize_ingredient(text), synonyms)
    if not canonical:
        raise PantryEditError("invalid", "That is not a name for something to buy.", "name")
    return canonical


def _line(
    name: str,
    quantity: float | None,
    unit: str | None,
    synonyms: Mapping[str, str],
    shelf_life: Mapping[str, ShelfLifeEntry],
    base: GroceryListItem | None = None,
) -> GroceryListItem:
    """A manual line: its section from the same category resolver the pantry uses, its wording from the same
    quantity display the generated lines use. `base` carries over what an edited line already had (its
    reasons, its tick)."""
    quantities = [GroceryQuantity(quantity=quantity, unit=unit)] if quantity is not None else []
    # What the user typed is shown as typed: only a generated line rounds a count up.
    pair = [(quantity, unit)]
    text = describe_quantities(name, pair, synonyms, round_counts=False) if quantity is not None else None
    amount = describe_amount(name, pair, synonyms, round_counts=False) if quantity is not None else None
    section = CATEGORY_TO_SECTION[resolve_category(name, shelf_life)]
    update = {
        "name": name,
        "quantities": quantities,
        "quantity_text": text,
        "amount_text": amount,
        "section": section,
        "manual": True,
        "is_staple": False,
        "verify_note": None,
        "covered_note": None,
    }
    if base is not None:
        return base.model_copy(update=update)
    return GroceryListItem(
        name=name,
        quantities=quantities,
        quantity_text=text,
        amount_text=amount,
        needed_for=[],
        importance="important",
        section=section,
        is_staple=False,
        verify_note=None,
        manual=True,
    )


async def _write(
    pantry_db: Database,
    grocery_list: GroceryList,
    items: Sequence[GroceryListItem],
    plan: GroceryPlanInfo | None,
) -> GroceryList:
    sections = sort_sections(items)
    if plan is not None:
        # Every write of the list holds the plan JSON to its own rules (pantry.plan_coherence).
        plan = coherent_plan(plan, {i.name for i in items}, "grocery_edit._write")
    await pantry_db.execute(
        "UPDATE grocery_lists SET items = ?, plan = ? WHERE id = ?",
        (
            json.dumps([s.model_dump(mode="json") for s in sections]),
            plan.model_dump_json() if plan else None,
            grocery_list.id,
        ),
    )
    return GroceryList(
        id=grocery_list.id,
        status=grocery_list.status,
        created_at=grocery_list.created_at,
        sections=sections,
        plan=plan,
    )


def _released(plan: GroceryPlanInfo, name: str) -> GroceryPlanInfo:
    """The plan once `name` is a line the user put on the list: it is no longer bought or taken off, and the
    answer recorded for it is forgotten."""
    if name not in plan.dismissed and name not in plan.stocked:
        return plan
    plan = plan.model_copy(
        update={
            "dismissed": [n for n in plan.dismissed if n != name],
            "stocked": [n for n in plan.stocked if n != name],
            "stocked_as": {n: v for n, v in plan.stocked_as.items() if n != name},
        }
    )
    return forget(plan, [name])


async def _context(
    pantry_db: Database | None, synonym_map: Mapping[str, str] | None
) -> tuple[Database, Mapping[str, str], Mapping[str, ShelfLifeEntry]]:
    db = pantry_db or get_pantry_db()
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())
    return db, synonyms, await load_shelf_life_map(db)


async def add_grocery_item(
    name: str,
    quantity: float | None = None,
    unit: str | None = None,
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> GroceryList:
    """Adds one line by hand to the active list (starting a list if there is none). The section is worked
    out from the name; quantity and unit are optional. A name already on the list is a conflict, not a
    second line."""
    db, synonyms, shelf_life = await _context(pantry_db, synonym_map)
    canonical = _canonical(name, synonyms)
    amount, unit_text = _clean_amount(quantity, unit)
    if problem := whole_only_problem(amount, canonical=canonical, raw_name=clean_name(name), unit=unit_text):
        raise PantryEditError("invalid", problem, "quantity")
    async with list_write_lock():
        current = await get_grocery_list(pantry_db=db)
        if current is None:
            list_id = await db.execute("INSERT INTO grocery_lists (status, items) VALUES ('active', '[]')")
            await prune_superseded_lists(db)
            row = await db.fetch_one("SELECT created_at FROM grocery_lists WHERE id = ?", (list_id,))
            created = parse_sqlite_timestamp(row["created_at"]) if row else None
            if created is None:
                raise RuntimeError("grocery_lists row vanished immediately after insert")
            current = GroceryList(id=list_id, status="active", created_at=created, sections=[])
        items = _all_items(current)
        if any(i.name == canonical for i in items):
            raise PantryEditError("conflict", f"{canonical} is already on your list.", "name")
        if len(items) >= MAX_LIST_ITEMS:
            raise PantryEditError("invalid", f"A list holds at most {MAX_LIST_ITEMS} items.", "name")
        plan = current.plan
        if plan is not None:
            plan = _released(plan, canonical)
        items.append(_line(canonical, amount, unit_text, synonyms, shelf_life))
        return await _write(db, current, items, plan)


async def edit_grocery_item(
    list_id: int,
    item_name: str,
    changes: Mapping[str, Any],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> GroceryList:
    """Changes one line: `name`, `quantity` and/or `unit` (a key present with null clears that field). A
    line the user edits becomes theirs (manual), so the plan will not overwrite it. A rename that moves it
    to another aisle moves it; a rename to a name already on the list is a conflict."""
    unknown = sorted(set(changes) - {"name", "quantity", "unit"})
    if unknown:
        raise PantryEditError("invalid", f"Cannot edit {', '.join(unknown)}.", unknown[0])
    db, synonyms, shelf_life = await _context(pantry_db, synonym_map)
    target = _canonical(item_name, synonyms)
    async with list_write_lock():
        current = await get_grocery_list(list_id=list_id, pantry_db=db)
        if current is None:
            raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
        items = _all_items(current)
        found = next((i for i in items if i.name == target), None)
        if found is None:
            raise PantryEditError("not_found", f"{target} is not on this list.", "item_name")
        new_name = _canonical(str(changes["name"]), synonyms) if "name" in changes else found.name
        if new_name != found.name and any(i.name == new_name for i in items):
            raise PantryEditError("conflict", f"{new_name} is already on your list.", "name")
        had = found.quantities[0] if found.quantities else GroceryQuantity(quantity=None, unit=None)
        quantity, unit = _clean_amount(
            changes.get("quantity", had.quantity),
            changes.get("unit", had.unit),
        )
        if problem := whole_only_problem(quantity, canonical=new_name, raw_name=new_name, unit=unit):
            raise PantryEditError("invalid", problem, "quantity")
        edited = _line(new_name, quantity, unit, synonyms, shelf_life, base=found)
        plan = current.plan
        if plan is not None and new_name != found.name:
            # The line is now one the user typed under a new name: if the plan had that name as bought or
            # taken off, it is neither any more (the same as adding it by hand); the old name's answer goes.
            if found.name in plan.dismissed:
                plan = plan.model_copy(update={"dismissed": [n for n in plan.dismissed if n != found.name]})
                plan = forget(plan, [found.name])
            plan = _released(plan, new_name)
        return await _write(db, current, [edited if i is found else i for i in items], plan)


async def remove_grocery_items(
    list_id: int,
    item_names: Sequence[str] | None = None,
    checked_only: bool = False,
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> tuple[GroceryList, list[GroceryListItem]]:
    """Removes the named lines, or every ticked one (`checked_only`). Returns the list and exactly what was
    removed, which is what an undo sends back. A removed generated line is remembered, so a plan edit does not
    bring it back."""
    db, synonyms, _shelf = await _context(pantry_db, synonym_map)
    wanted = {_canonical(n, synonyms) for n in item_names or []}
    if not wanted and not checked_only:
        raise PantryEditError("invalid", "Say which items to remove.", "item_names")
    async with list_write_lock():
        current = await get_grocery_list(list_id=list_id, pantry_db=db)
        if current is None:
            raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
        items = _all_items(current)
        gone = [i for i in items if i.name in wanted or (checked_only and i.checked)]
        gone_names = {i.name for i in gone}
        plan = current.plan
        if plan is not None:
            # A dismissal says "the PLAN may not put this back". A line the user typed is theirs: removing it
            # says nothing about the plan. A line only a kept recommendation put there answers that
            # recommendation, not the plan, so it is not dismissed either. But a line the plan ALSO needs is
            # one line to the user: removing it declines the need they can see, the plan's included.
            generated = [
                i.name for i in gone if not i.manual and (not i.for_kept or _needed_by_plan(i, plan))
            ]
            plan = plan.model_copy(update={"dismissed": [*dict.fromkeys([*plan.dismissed, *generated])]})
            plan = record(plan, {i.name: i.quantities for i in gone if i.name in generated}, "declined")
        saved = await _write(db, current, [i for i in items if i.name not in gone_names], plan)
        # Removing a line is saying "not now" to the pantry panel for it, so it is not offered straight back.
        await record_dismissals(db, gone_names)
        return saved, gone


async def restore_grocery_items(
    list_id: int,
    restored: Sequence[GroceryListItem],
    pantry_db: Database | None = None,
) -> GroceryList:
    """Puts removed lines back (undo), with their tick and aisle as they were. A name that is back on the list
    already is left alone, and so is a name the plan records as bought since it was removed: it is in the
    pantry now, and putting its line back would say it still has to be bought. Those come back in
    `not_restored`."""
    db = pantry_db or get_pantry_db()
    async with list_write_lock():
        current = await get_grocery_list(list_id=list_id, pantry_db=db)
        if current is None:
            raise PantryEditError("not_found", f"No grocery list {list_id}.", "list_id")
        items = _all_items(current)
        present = {i.name for i in items}
        plan = current.plan
        bought = set(plan.stocked) if plan is not None else set()
        back = [i for i in restored if i.name not in present and i.name not in bought]
        not_restored = [i.name for i in restored if i.name in bought and i.name not in present]
        if len(items) + len(back) > MAX_LIST_ITEMS:
            raise PantryEditError("invalid", f"A list holds at most {MAX_LIST_ITEMS} items.", "items")
        if plan is not None:
            names = {i.name for i in back}
            plan = plan.model_copy(update={"dismissed": [n for n in plan.dismissed if n not in names]})
            plan = forget(plan, sorted(names))
        saved = await _write(db, current, [*items, *back], plan)
        return saved.model_copy(update={"not_restored": list(dict.fromkeys(not_restored))})
