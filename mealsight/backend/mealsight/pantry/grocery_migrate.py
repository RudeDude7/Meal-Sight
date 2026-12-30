"""Bringing grocery lists written by an older version up to what the current code would have written.

A list is stored, and what is stored is what the page shows, so a change to how a line is written does nothing
for the lists already saved. Two changes were like that:

  - A bought line used to stay on the list, marked `stocked`, after it went into the pantry. Now it leaves. An
    old list still holds such lines, so "In the basket" kept showing things the pantry already had.
  - A countable line is now a whole number (0.25 carrot is 1 carrot) and carries its amount beside its name
    (`amount_text`). An old list still holds 0.25 and 1.25.

The fix is to rewrite the stored lists once, at startup, with the SAME functions the write path uses, so the
stored value and the shown value are one thing, not a display tweak over old data. It is idempotent: a list
already in the current form is not touched, so running it on every start costs one read.

Only 'active' and 'recommendation' lists are rewritten: a 'replaced' one is history and is pruned
(mealsight.pantry.grocery_retention).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.synonyms import load_synonym_map
from mealsight.pantry.grocery import list_write_lock, sort_sections
from mealsight.pantry.models import GroceryListItem, GroceryListSection, GroceryPlanInfo, GroceryQuantity
from mealsight.pantry.plan_coherence import coherent_plan
from mealsight.pantry.quantity_display import describe_amount, describe_quantities
from mealsight.pantry.unit_compat import is_discrete
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.pantry.grocery_migrate")


def normalize_item(item: GroceryListItem, synonyms: Mapping[str, str]) -> GroceryListItem:
    """The line as the current code would have written it (a typed line keeps the amount typed)."""
    manual = item.manual
    quantities = [
        GroceryQuantity(
            quantity=math.ceil(q.quantity - 1e-9)
            if not manual and q.quantity is not None and is_discrete(q.unit)
            else q.quantity,
            unit=q.unit,
        )
        for q in item.quantities
    ]
    pairs = [(q.quantity, q.unit) for q in quantities]
    return item.model_copy(
        update={
            "quantities": quantities,
            "quantity_text": describe_quantities(item.name, pairs, synonyms, round_counts=not manual),
            "amount_text": describe_amount(item.name, pairs, synonyms, round_counts=not manual),
        }
    )


def normalize_sections(
    sections: Sequence[GroceryListSection],
    plan: GroceryPlanInfo | None,
    synonyms: Mapping[str, str],
) -> tuple[list[GroceryListSection], GroceryPlanInfo | None]:
    """The list with bought lines taken off (their names kept on the plan) and every other line rewritten."""
    kept: list[GroceryListItem] = []
    stocked: list[str] = []
    for section in sections:
        for item in section.items:
            if item.stocked:
                stocked.append(item.name)
            else:
                kept.append(normalize_item(item, synonyms))
    if plan is not None and stocked:
        plan = plan.model_copy(update={"stocked": [*dict.fromkeys([*plan.stocked, *stocked])]})
    return sort_sections(kept), plan


async def migrate_stored_lists(db: Database | None = None, synonyms: Mapping[str, str] | None = None) -> int:
    """Rewrites each active or recommendation list not in the current form; returns how many changed."""
    db = db or get_pantry_db()
    synonyms = synonyms if synonyms is not None else await load_synonym_map(get_recipe_db())
    changed = 0
    async with list_write_lock():
        rows = await db.fetch_all(
            "SELECT id, items, plan FROM grocery_lists WHERE status IN ('active', 'recommendation')"
        )
        for row in rows:
            sections = [GroceryListSection.model_validate(raw) for raw in json.loads(row["items"])]
            plan = GroceryPlanInfo.model_validate_json(row["plan"]) if row["plan"] else None
            new_sections, new_plan = normalize_sections(sections, plan, synonyms)
            if new_plan is not None:
                new_plan = coherent_plan(
                    new_plan, {i.name for s in new_sections for i in s.items}, "grocery_migrate"
                )
            items_json = json.dumps([s.model_dump(mode="json") for s in new_sections])
            plan_json = new_plan.model_dump_json() if new_plan is not None else None
            old_items = json.dumps([s.model_dump(mode="json") for s in sections])
            old_plan = plan.model_dump_json() if plan is not None else None
            if items_json == old_items and plan_json == old_plan:
                continue
            await db.execute(
                "UPDATE grocery_lists SET items = ?, plan = ? WHERE id = ?",
                (items_json, plan_json, row["id"]),
            )
            changed += 1
    if changed:
        logger.info("grocery_lists_migrated", lists=changed)
    return changed
