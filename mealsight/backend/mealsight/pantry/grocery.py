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
import weakref
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.models import Importance
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.category import Category, resolve_category
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    GrocerySection,
    RecipeMissingIngredients,
)
from mealsight.pantry.quantity_display import describe_quantities
from mealsight.pantry.shelf_life import ShelfLifeEntry, load_shelf_life_map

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
    quantities = [
        GroceryQuantity(quantity=quantity, unit=unit)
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
        list_id = await pantry_db.execute(
            "INSERT INTO grocery_lists (status, items) VALUES (?, ?)",
            ("recommendation" if replacing_plan else "active", _items_json(sections)),
        )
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
    return GroceryList(
        id=row["id"],
        status=row["status"],
        created_at=parse_sqlite_timestamp(row["created_at"]),
        sections=sections,
        plan=GroceryPlanInfo.model_validate_json(row["plan"]) if row["plan"] else None,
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
                item.model_copy(update={"checked": checked}) if item.name == canonical else item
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
) -> GroceryList:
    """Makes a confirmed meal plan's shopping list THE active grocery list.

    Same plan (the active list already carries this plan_id): the list is updated in place, same id, and every
    item that is still on it keeps the tick it had, so editing a confirmed plan never loses what was ticked.
    Any other active list (another plan, or a recommendation's) is marked 'replaced' and kept, not deleted;
    the new list starts with `checked_names` ticked (what the user had ticked on the plan before confirming).
    """
    async with list_write_lock():
        return await _save_plan_list(plan, sections, checked_names, pantry_db)


async def _save_plan_list(
    plan: GroceryPlanInfo,
    sections: Sequence[GroceryListSection],
    checked_names: Sequence[str],
    pantry_db: Database | None,
) -> GroceryList:
    pantry_db = pantry_db or get_pantry_db()
    current = await get_grocery_list(pantry_db=pantry_db)

    if current is not None and current.plan is not None and current.plan.plan_id == plan.plan_id:
        # The same plan edited: the user's own lines, ticks and removals all carry over.
        dismissed = current.plan.dismissed
        plan = plan.model_copy(update={"dismissed": dismissed})
        ticked = {item.name for section in current.sections for item in section.items if item.checked}
        merged = _with_checked(carry_forward(current.sections, sections, dismissed), ticked)
        await pantry_db.execute(
            "UPDATE grocery_lists SET items = ?, plan = ? WHERE id = ?",
            (_items_json(merged), plan.model_dump_json(), current.id),
        )
        saved = await get_grocery_list(list_id=current.id, pantry_db=pantry_db)
        if saved is None:
            raise RuntimeError(f"grocery_lists row {current.id} vanished immediately after update")
        return saved

    # Another plan, or a recommendation's list, is replaced: the lines the user typed in by hand come across.
    merged = _with_checked(carry_forward(current.sections if current else None, sections), set(checked_names))
    await pantry_db.execute("UPDATE grocery_lists SET status = 'replaced' WHERE status = 'active'")
    list_id = await pantry_db.execute(
        "INSERT INTO grocery_lists (status, items, plan) VALUES ('active', ?, ?)",
        (_items_json(merged), plan.model_copy(update={"dismissed": []}).model_dump_json()),
    )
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
