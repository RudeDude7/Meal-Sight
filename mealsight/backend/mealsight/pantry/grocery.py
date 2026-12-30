"""create_grocery_list / get_grocery_list — turns each recipe's missing
ingredients into one deduplicated, store-organized grocery list, and
reads one back.

Deterministic, no LLM calls. Cost estimation is explicitly out of scope
— grocery_lists.estimated_total_cost is left null everywhere in this
module, since no price data exists anywhere in this project to base a
real number on; fabricating one would be worse than leaving it empty.
"""

from __future__ import annotations

import asyncio
import json
import math
import weakref
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.models import Importance
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.specificity import find_full_specificity_match
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.category import Category, resolve_category
from mealsight.pantry.grocery_retention import prune_superseded_lists
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    GrocerySection,
    RecipeMissingIngredients,
    ReconcileSummary,
)
from mealsight.pantry.plan_answers import surviving_answers
from mealsight.pantry.plan_coherence import coherent_plan
from mealsight.pantry.quantity_display import describe_amount, describe_quantities
from mealsight.pantry.shelf_life import ShelfLifeEntry, load_shelf_life_map
from mealsight.pantry.unit_compat import is_discrete

# Fixed display order — only sections that actually have at least one
# item end up in the returned/persisted GroceryList.
SECTION_ORDER: tuple[GrocerySection, ...] = (
    "produce",
    "protein",
    "dairy",
    "bakery",
    "pantry",
    "frozen",
    "spices",
    "other",
)

# mealsight.pantry.category.resolve_category's eight categories map onto
# this module's eight store sections — every one of resolve_category's
# possible outputs is a key here, so this lookup itself never needs an
# "other" fallback (resolve_category already provides one of its own).
CATEGORY_TO_SECTION: dict[Category, GrocerySection] = {
    "protein": "protein",
    "vegetable": "produce",
    "fruit": "produce",
    "dairy": "dairy",
    "grain": "pantry",
    "condiment": "pantry",
    "spice": "spices",
    "other": "other",
}

# Common staples a real kitchen usually already has open, even if a
# photo never caught them — flagged to verify rather than assumed to
# need buying, per the task's explicit instruction not to assume they
# must be bought.
STAPLE_ITEMS: frozenset[str] = frozenset(
    {
        "oil",
        "olive oil",
        "vegetable oil",
        "canola oil",
        "salt",
        "pepper",
        "black pepper",
        "flour",
        # The synonym table resolves "flour" to this, and the list is keyed on the resolved name, so
        # without it the most common baking staple lost its verify note (68 recipe lines).
        "all purpose flour",
        "sugar",
        "butter",
        "cumin",
        "paprika",
        "cinnamon",
        "oregano",
        "garlic powder",
        "onion powder",
        "chili powder",
        "cayenne pepper",
        "baking powder",
        "baking soda",
        "vanilla extract",
    }
)

_IMPORTANCE_RANK: dict[Importance, int] = {"critical": 0, "important": 1, "optional": 2}
_RANK_TO_IMPORTANCE: dict[int, Importance] = {
    rank: importance for importance, rank in _IMPORTANCE_RANK.items()
}


@dataclass
class _Aggregate:
    quantities: dict[str | None, float | None] = field(default_factory=dict)
    needed_for: list[str] = field(default_factory=list)
    importance_rank: int = _IMPORTANCE_RANK["optional"]
    # One note per contribution that was covered; `uncovered` flips on the first contribution that
    # was genuinely missing, and then no note is shown.
    covered_notes: list[str] = field(default_factory=list)
    uncovered: bool = False
    needed_on: set[str] = field(default_factory=set)


def _build_item(
    canonical: str,
    agg: _Aggregate,
    shelf_life_map: Mapping[str, ShelfLifeEntry],
    synonyms: Mapping[str, str],
) -> GroceryListItem:
    # The shopping line is what is bought, so a countable item is a whole number of them (0.25 carrot is 1
    # carrot, 2.5 eggs is 3). The recipe keeps its exact amount; only this total rounds up. Weights and
    # volumes are left exactly as they are.
    quantities = [
        GroceryQuantity(
            quantity=math.ceil(quantity - 1e-9) if quantity is not None and is_discrete(unit) else quantity,
            unit=unit,
        )
        for unit, quantity in sorted(agg.quantities.items(), key=lambda pair: pair[0] or "")
    ]
    importance = _RANK_TO_IMPORTANCE[agg.importance_rank]

    category = resolve_category(canonical, shelf_life_map)
    section = CATEGORY_TO_SECTION[category]

    is_staple = canonical in STAPLE_ITEMS
    verify_note = (
        f"Commonly already on hand — verify you're actually out of {canonical} before buying more."
        if is_staple
        else None
    )

    return GroceryListItem(
        name=canonical,
        quantities=quantities,
        needed_for=agg.needed_for,
        importance=importance,
        section=section,
        is_staple=is_staple,
        verify_note=verify_note,
        quantity_text=describe_quantities(canonical, [(q.quantity, q.unit) for q in quantities], synonyms),
        amount_text=describe_amount(canonical, [(q.quantity, q.unit) for q in quantities], synonyms),
        covered_note=None if agg.uncovered else " ".join(agg.covered_notes) or None,
        needed_on=sorted(agg.needed_on),
    )


async def create_grocery_list(
    missing_by_recipe: Sequence[RecipeMissingIngredients],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
    persist: bool = True,
) -> GroceryList:
    """Aggregates every recipe's missing ingredients into one grocery
    list, persists it to grocery_lists with status 'active', and returns
    the structured result.

    persist=False builds the same list without writing anything (id 0, status "plan"). A meal plan uses
    that: it holds its own list, checks and all, in the browser, and must not replace the active list the
    Grocery page shows (which a recommendation made) every time a day is swapped.

    Deduplication is on canonical name (normalize + resolve, same as
    every other pantry function): two recipes both missing "garlic"
    produce one line. Quantities combine only when their units match —
    2 cloves + 3 cloves becomes one (5, "clove") entry — because
    converting between genuinely different units (2 cloves + 1 head)
    isn't something this project has a conversion table for and
    shouldn't silently guess at; mismatched units stay as separate
    GroceryQuantity entries on the same line instead.
    """
    pantry_db = pantry_db or get_pantry_db()
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())
    shelf_life_map = await load_shelf_life_map(pantry_db)

    aggregates: dict[str, _Aggregate] = {}
    for recipe in missing_by_recipe:
        for ingredient in recipe.missing_ingredients:
            canonical = resolve_canonical(normalize_ingredient(ingredient.name), synonym_map)
            agg = aggregates.setdefault(canonical, _Aggregate())

            if ingredient.quantity is None:
                agg.quantities.setdefault(ingredient.unit, None)
            else:
                current = agg.quantities.get(ingredient.unit) or 0.0
                agg.quantities[ingredient.unit] = current + ingredient.quantity

            if recipe.recipe_name not in agg.needed_for:
                agg.needed_for.append(recipe.recipe_name)
            if recipe.day:
                agg.needed_on.add(recipe.day)
            agg.importance_rank = min(agg.importance_rank, _IMPORTANCE_RANK[ingredient.importance])
            if ingredient.covered_note is None:
                agg.uncovered = True
            elif ingredient.covered_note not in agg.covered_notes:
                agg.covered_notes.append(ingredient.covered_note)

    items_by_section: dict[GrocerySection, list[GroceryListItem]] = {}
    for canonical, agg in aggregates.items():
        item = _build_item(canonical, agg, shelf_life_map, synonym_map)
        items_by_section.setdefault(item.section, []).append(item)

    sections = [
        GroceryListSection(section=section, items=sorted(items_by_section[section], key=lambda i: i.name))
        for section in SECTION_ORDER
        if section in items_by_section
    ]

    if not persist:
        return GroceryList(id=0, status="plan", created_at=datetime.now(UTC), sections=sections)

    # A confirmed meal plan's list is THE grocery list until another plan replaces it: a recommendation's
    # list is kept (status 'recommendation') but does not take its place on the Grocery page.
    async with list_write_lock():
        active = await get_grocery_list(pantry_db=pantry_db)
        replacing_plan = active is not None and active.plan is not None
        if not replacing_plan and active is not None:
            # What the user typed in by hand is not lost to the next recommendation.
            sections = carry_forward(active.sections, sections)
        if not replacing_plan:
            # One active list at a time: the one this replaces is retired, not left behind. (The schema
            # enforces it too: a second active row cannot be written.)
            await pantry_db.execute("UPDATE grocery_lists SET status = 'replaced' WHERE status = 'active'")
        list_id = await pantry_db.execute(
            "INSERT INTO grocery_lists (status, items) VALUES (?, ?)",
            ("recommendation" if replacing_plan else "active", _items_json(sections)),
        )
        await prune_superseded_lists(pantry_db)
    row = await pantry_db.fetch_one(
        "SELECT id, status, created_at FROM grocery_lists WHERE id = ?", (list_id,)
    )
    if row is None:
        raise RuntimeError(f"grocery_lists row {list_id} vanished immediately after insert")

    return GroceryList(
        id=row["id"],
        status=row["status"],
        created_at=parse_sqlite_timestamp(row["created_at"]),
        sections=sections,
    )


async def get_grocery_list(
    list_id: int | None = None, pantry_db: Database | None = None
) -> GroceryList | None:
    """Fetches one grocery list by id, or — if list_id is None — the
    most recently created list with status 'active'. Returns None if no
    matching list exists, rather than raising."""
    pantry_db = pantry_db or get_pantry_db()

    if list_id is not None:
        row = await pantry_db.fetch_one(
            "SELECT id, status, created_at, items, plan FROM grocery_lists WHERE id = ?", (list_id,)
        )
    else:
        row = await pantry_db.fetch_one(
            "SELECT id, status, created_at, items, plan FROM grocery_lists "
            "WHERE status = 'active' ORDER BY id DESC LIMIT 1"
        )

    if row is None:
        return None

    sections = [GroceryListSection.model_validate(raw) for raw in json.loads(row["items"])]
    plan = GroceryPlanInfo.model_validate_json(row["plan"]) if row["plan"] else None
    released: list[str] = []
    if plan is not None and plan.stocked:
        held = set(await stocked_still_held(plan, pantry_db))
        released = [n for n in plan.stocked if n not in held]
    return GroceryList(
        id=row["id"],
        status=row["status"],
        created_at=parse_sqlite_timestamp(row["created_at"]),
        sections=sections,
        plan=plan,
        stocked_released=released,
    )


# A tick (or a plan edit) reads the list's JSON, changes it and writes it back. Two at once, as when a user
# ticks two items quickly, would each read the same list and the second write would undo the first, so they
# take turns.
_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def list_write_lock() -> asyncio.Lock:
    """The one lock every write to a grocery list takes. One per event loop (the server has exactly one; a
    test suite makes a loop per test, and a lock that had waited in one loop cannot be used in another)."""
    loop = asyncio.get_running_loop()
    lock = _LOCKS.get(loop)
    if lock is None:
        lock = _LOCKS[loop] = asyncio.Lock()
    return lock


async def set_grocery_item_checked(
    list_id: int,
    item_name: str,
    checked: bool = True,
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> GroceryList | None:
    """Marks one item on one grocery list checked (or unchecked). Returns
    the updated list, or None if list_id doesn't exist. An item_name not
    actually on the list is a no-op — the list is returned unchanged."""
    async with list_write_lock():
        return await _set_checked(list_id, item_name, checked, pantry_db, synonym_map)


async def _set_checked(
    list_id: int,
    item_name: str,
    checked: bool,
    pantry_db: Database | None,
    synonym_map: Mapping[str, str] | None,
) -> GroceryList | None:
    pantry_db = pantry_db or get_pantry_db()
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())

    grocery_list = await get_grocery_list(list_id=list_id, pantry_db=pantry_db)
    if grocery_list is None:
        return None

    canonical = resolve_canonical(normalize_ingredient(item_name), synonym_map)
    updated_sections = [
        GroceryListSection(
            section=section.section,
            items=[
                item.model_copy(update={"checked": checked, "quantity_increased": False})
                if item.name == canonical
                else item
                for item in section.items
            ],
        )
        for section in grocery_list.sections
    ]

    items_json = json.dumps([section.model_dump(mode="json") for section in updated_sections])
    await pantry_db.execute("UPDATE grocery_lists SET items = ? WHERE id = ?", (items_json, list_id))

    return GroceryList(
        id=grocery_list.id,
        status=grocery_list.status,
        created_at=grocery_list.created_at,
        sections=updated_sections,
        plan=grocery_list.plan,
    )


async def save_plan_grocery_list(
    plan: GroceryPlanInfo,
    sections: Sequence[GroceryListSection],
    checked_names: Sequence[str] = (),
    pantry_db: Database | None = None,
    evaluated_at: str | None = None,
) -> GroceryList:
    """Makes a confirmed meal plan's shopping list THE active grocery list.

    `evaluated_at` is when the sections were worked out against the pantry (UTC, ISO), or None when unknown: a
    newer evaluation than a purchase already counts it, an older or missing one does not (see plan_answers).

    Same plan (the active list already carries this plan_id): the list is updated in place, same id, and every
    item that is still on it keeps the tick it had, so editing a confirmed plan never loses what was ticked.
    Any other active list (another plan, or a recommendation's) is marked 'replaced' and kept, not deleted;
    the new list starts with `checked_names` ticked (what the user had ticked on the plan before confirming).
    """
    async with list_write_lock():
        return await _save_plan_list(plan, sections, checked_names, pantry_db, evaluated_at)


async def stocked_still_held(plan: GroceryPlanInfo, pantry_db: Database) -> list[str]:
    """The plan's stocked lines the pantry still holds, in order.

    `plan.stocked` records that a line was bought; that stops being true when what answered it is gone
    (deleted, or used up: a row is deleted at zero). A line is answered by the row named in `plan.stocked_as`,
    else by one of its own name, found the way the cook finds a pantry row (the exact name, else a more
    specific one such as "dried yeast" for "yeast")."""
    if not plan.stocked:
        return []
    synonyms = await load_synonym_map(get_recipe_db())
    rows = await pantry_db.fetch_all("SELECT name FROM pantry")
    held = frozenset(resolve_canonical(normalize_ingredient(str(r["name"])), synonyms) for r in rows)
    out: list[str] = []
    for line in plan.stocked:
        answer = resolve_canonical(normalize_ingredient(plan.stocked_as.get(line, line)), synonyms)
        if answer in held or find_full_specificity_match(answer, held) is not None:
            out.append(line)
    return out


async def _save_plan_list(
    plan: GroceryPlanInfo,
    sections: Sequence[GroceryListSection],
    checked_names: Sequence[str],
    pantry_db: Database | None,
    evaluated_at: str | None = None,
) -> GroceryList:
    pantry_db = pantry_db or get_pantry_db()
    current = await get_grocery_list(pantry_db=pantry_db)

    if current is not None and current.plan is not None and current.plan.plan_id == plan.plan_id:
        # The same plan edited: the user's own lines, ticks and removals all carry over.
        # What the user did about a line (bought it, took it off) answers the need as it stood. One decision,
        # for both kinds, of which answers still apply: a bought line whose pantry row is gone or too small, a
        # declined line whose need grew or that left the plan and came back, are needed again.
        answered = await surviving_answers(current.plan, sections, pantry_db, evaluated_at)
        merged, summary = reconcile_plan_list(
            current.sections,
            answered.sections,
            answered.dismissed,
            answered.stocked,
            answered.remainder,
        )
        needed_now = {i.name for section in answered.sections for i in section.items}
        kept = [n for n in answered.stocked if n in needed_now]
        plan = plan.model_copy(
            update={
                "dismissed": answered.dismissed,
                "stocked": kept,
                "stocked_as": {n: a for n, a in current.plan.stocked_as.items() if n in kept},
                "answers": {
                    n: a for n, a in answered.answers.items() if n in kept or n in answered.dismissed
                },
                "evaluated_at": evaluated_at,
            }
        )
        plan = coherent_plan(
            plan, {i.name for section in merged for i in section.items}, "grocery._save_plan_list"
        )
        await pantry_db.execute(
            "UPDATE grocery_lists SET items = ?, plan = ? WHERE id = ?",
            (_items_json(merged), plan.model_dump_json(), current.id),
        )
        saved = await get_grocery_list(list_id=current.id, pantry_db=pantry_db)
        if saved is None:
            raise RuntimeError(f"grocery_lists row {current.id} vanished immediately after update")
        return saved.model_copy(update={"reconcile": summary})

    # Another plan, or a recommendation's list, is replaced: the lines the user typed in by hand come across.
    merged = _with_checked(carry_forward(current.sections if current else None, sections), set(checked_names))
    await pantry_db.execute("UPDATE grocery_lists SET status = 'replaced' WHERE status = 'active'")
    list_id = await pantry_db.execute(
        "INSERT INTO grocery_lists (status, items, plan) VALUES ('active', ?, ?)",
        (
            _items_json(merged),
            plan.model_copy(
                update={
                    "dismissed": [],
                    "stocked": [],
                    "stocked_as": {},
                    "answers": {},
                    "evaluated_at": evaluated_at,
                }
            ).model_dump_json(),
        ),
    )
    await prune_superseded_lists(pantry_db)
    saved = await get_grocery_list(list_id=list_id, pantry_db=pantry_db)
    if saved is None:
        raise RuntimeError(f"grocery_lists row {list_id} vanished immediately after insert")
    return saved


def sort_sections(items: Iterable[GroceryListItem]) -> list[GroceryListSection]:
    """Items in the fixed store-aisle order, each section sorted by name; empty sections are left out."""
    by_section: dict[GrocerySection, list[GroceryListItem]] = {}
    for item in items:
        by_section.setdefault(item.section, []).append(item)
    return [
        GroceryListSection(section=section, items=sorted(by_section[section], key=lambda i: i.name))
        for section in SECTION_ORDER
        if section in by_section
    ]


def carry_forward(
    old: Sequence[GroceryListSection] | None,
    new: Sequence[GroceryListSection],
    dismissed: Collection[str] = (),
) -> list[GroceryListSection]:
    """The new generated list, with what the user did to the old one kept.

    A line the user added or edited by hand (manual), or that keeping a recommendation put there, comes across
    with its tick. If the new list also needs
    that ingredient, the user's line wins and takes the generated line's reasons (needed_for, needed_on); two
    lines for one name would break ticking by name. A generated line the user removed (`dismissed`) stays off.
    """
    mine = {i.name: i for section in old or () for i in section.items if i.manual or i.for_kept}
    items: list[GroceryListItem] = []
    for section in new:
        for item in section.items:
            if item.name in dismissed:
                continue
            kept = mine.pop(item.name, None)
            if kept is None:
                items.append(item)
            else:
                items.append(
                    kept.model_copy(
                        update={
                            "needed_for": item.needed_for,
                            "needed_on": item.needed_on,
                            "importance": item.importance,
                        }
                    )
                )
    items.extend(mine.values())
    return sort_sections(items)


def quantity_increased(old: Sequence[GroceryQuantity], new: Sequence[GroceryQuantity]) -> bool:
    """Does the list now ask for MORE than it did? Compared unit by unit (2 cloves and 1 head are not
    comparable), so a unit the old line did not have, with an amount, counts as more. A line with no stated
    amount before ("some") and an amount now counts too; one with no amount now cannot be said to have grown.
    A decrease is never "more": buying extra is harmless, so it needs no mark."""

    def totals(quantities: Sequence[GroceryQuantity]) -> dict[str | None, float]:
        out: dict[str | None, float] = {}
        for q in quantities:
            if q.quantity is not None:
                key = q.unit.lower() if q.unit else None
                out[key] = out.get(key, 0.0) + q.quantity
        return out

    before, now = totals(old), totals(new)
    return any(amount > before.get(unit, 0.0) + 1e-9 for unit, amount in now.items())


def reconcile_plan_list(
    old: Sequence[GroceryListSection],
    new: Sequence[GroceryListSection],
    dismissed: Collection[str] = (),
    stocked: Collection[str] = (),
    remainder: Collection[str] = (),
) -> tuple[list[GroceryListSection], ReconcileSummary]:
    """A confirmed plan's list after it changed: what the plan needs, and what the user did to the old one.

    The plan can say what is NEEDED; only the user knows what was BOUGHT. So each line is kept or
    dropped by what the user did to it, which covers "has not shopped yet" and "shopped, then changed their
    mind" without the system having to tell them apart:

      still needed             the new line, with its tick and its `stocked` mark carried over. One not on
                               the old list is `new_since_confirm`, unless it is in `remainder`: bought in
                               part and back with what is still short, which is the rest of a purchase and
                               is marked `remainder`, not new. The caller has already decided which
                               `stocked` and `dismissed` names still answer the need (pantry.plan_answers): a
                               purchase that no longer covers it, or a dismissal whose need grew, is not
                               passed in.
      added by hand / kept     untouched, whatever the plan now needs.
      stocked, not needed      off the list: it is in the pantry, which a plan change never touches.
      ticked, not needed       KEPT, still ticked, marked `dropped_from_plan`: nothing the user said they
                               bought is silently removed.
      neither, not needed      removed, and counted in the summary.
    """
    old_items = {i.name: i for section in old for i in section.items}
    summary_removed: list[str] = []
    kept_bought: list[str] = []
    in_pantry: list[str] = []
    added: list[str] = []
    rest: list[str] = []
    increased: list[str] = []
    items: list[GroceryListItem] = []
    needed: set[str] = set()
    for section in new:
        for item in section.items:
            if item.name in dismissed or item.name in stocked:
                continue  # taken off by the user, or bought and in the pantry: not put back as if new
            needed.add(item.name)
            before = old_items.get(item.name)
            if before is None and item.name in remainder:
                # Bought in part and back with what is still short: the rest of a purchase, not a new need.
                items.append(item.model_copy(update={"remainder": True}))
                rest.append(item.name)
            elif before is None:
                items.append(item.model_copy(update={"new_since_confirm": True}))
                added.append(item.name)
            elif before.manual or before.for_kept:
                items.append(
                    before.model_copy(
                        update={
                            "needed_for": item.needed_for,
                            "needed_on": item.needed_on,
                            "importance": item.importance,
                        }
                    )
                )
            else:
                more = before.checked and (
                    before.quantity_increased or quantity_increased(before.quantities, item.quantities)
                )
                if more and not before.quantity_increased:
                    increased.append(item.name)
                items.append(
                    item.model_copy(
                        update={
                            "checked": before.checked,
                            "stocked": before.stocked,
                            "new_since_confirm": before.new_since_confirm,
                            "remainder": before.remainder,
                            "quantity_increased": more,
                        }
                    )
                )
    for name, before in old_items.items():
        if name in needed:
            continue
        if before.manual or before.for_kept:
            items.append(before)
        elif before.stocked:
            in_pantry.append(name)
        elif before.checked:
            items.append(
                before.model_copy(update={"dropped_from_plan": True, "needed_for": [], "needed_on": []})
            )
            if not before.dropped_from_plan:
                kept_bought.append(name)
        else:
            summary_removed.append(name)
    needed_names = {i.name for section in new for i in section.items}
    # Bought and in the pantry, and the plan no longer needs them: the pantry keeps them.
    in_pantry.extend(n for n in stocked if n not in needed_names and n not in in_pantry)
    summary = ReconcileSummary(
        removed=summary_removed,
        kept_bought=kept_bought,
        in_pantry=in_pantry,
        added=added,
        remainder=rest,
        increased=increased,
    )
    return sort_sections(items), summary


def _with_checked(sections: Sequence[GroceryListSection], ticked: set[str]) -> list[GroceryListSection]:
    return [
        GroceryListSection(
            section=section.section,
            items=[item.model_copy(update={"checked": item.name in ticked}) for item in section.items],
        )
        for section in sections
    ]


def _items_json(sections: Sequence[GroceryListSection]) -> str:
    return json.dumps([section.model_dump(mode="json") for section in sections])
