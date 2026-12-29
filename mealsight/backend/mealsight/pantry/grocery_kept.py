"""Keeping a recommendation: the one the user is working toward, and the shopping that came with it.

This follows the meal plan's pattern, so the two stay consistent: one at a time, a second asks before it
replaces the first, nothing is dropped silently, and the grocery list is where the shopping lives.

OWNERSHIP. A confirmed meal plan owns the grocery list (its id travels with the list). Keeping a
recommendation does NOT take that over and does not replace the plan. Its missing items are added to
whatever list is active, tagged `for_kept`, and a tagged line is carried through plan edits and plan
replacement exactly as a hand-added line is (mealsight.pantry.grocery.carry_forward). So a plan and a kept
recommendation coexist: the plan keeps its list, and the recommendation's items sit in it until that
recipe is cooked or dropped. With no plan, they join the active list (the recommendation's own list, which
a later recommendation would otherwise replace).

The record is one row, shared like the list. All writes take the grocery write lock.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from mealsight.db import get_pantry_db
from mealsight.db.connection import Database
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import get_grocery_list, list_write_lock
from mealsight.pantry.grocery_edit import _all_items, _write
from mealsight.pantry.grocery_retention import prune_superseded_lists
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    KeptRecommendation,
)


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def recommendation_lines(sections: Sequence[GroceryListSection], recipe_name: str) -> list[GroceryListItem]:
    """The lines that were generated FOR this recommendation: the ones whose `needed_for` names its recipe.

    The list a recommendation returns is the merged active list, which also carries what the user typed in
    by hand and the lines of any recommendation already kept (grocery.carry_forward). Those are not this
    recipe's missing ingredients, so keeping must not adopt them: the card would count them as
    ingredients the recipe has, and dropping it would delete them. Provenance decides, not membership of
    the list: a hand-typed line the recipe ALSO needs has taken the recipe's `needed_for` and is its own.
    """
    return [
        item
        for section in sections
        for item in section.items
        if any(_same_name(recipe_name, needed) for needed in item.needed_for)
    ]


async def get_kept(pantry_db: Database | None = None) -> KeptRecommendation | None:
    db = pantry_db or get_pantry_db()
    row = await db.fetch_one("SELECT * FROM kept_recommendation WHERE id = 1")
    if row is None:
        return None
    return KeptRecommendation(
        session_id=row["session_id"],
        recipe_id=row["recipe_id"],
        recipe_name=row["recipe_name"],
        servings=row["servings"],
        item_names=json.loads(row["item_names"]),
        kept_at=parse_sqlite_timestamp(row["kept_at"]),
    )


async def _new_list(db: Database) -> GroceryList:
    list_id = await db.execute("INSERT INTO grocery_lists (status, items) VALUES ('active', '[]')")
    await prune_superseded_lists(db)
    row = await db.fetch_one("SELECT created_at FROM grocery_lists WHERE id = ?", (list_id,))
    if row is None:
        raise RuntimeError("grocery_lists row vanished immediately after insert")
    return GroceryList(
        id=list_id, status="active", created_at=parse_sqlite_timestamp(row["created_at"]), sections=[]
    )


def _without_unbought(
    items: Sequence[GroceryListItem],
) -> tuple[list[GroceryListItem], list[GroceryListItem]]:
    """(what stays, what goes): a line this recommendation put there goes only if nothing was bought
    for it yet
    (not ticked, not added to the pantry). A bought one stays and simply stops being the recommendation's.
    A line the user typed in by hand is theirs and always stays, even if the recipe needed it too."""
    stay: list[GroceryListItem] = []
    gone: list[GroceryListItem] = []
    for item in items:
        if not item.for_kept:
            stay.append(item)
        elif item.manual or item.checked or item.stocked:
            stay.append(item.model_copy(update={"for_kept": False}))
        else:
            gone.append(item)
    return stay, gone


async def keep_recommendation(
    info: KeptRecommendation,
    sections: Sequence[GroceryListSection],
    replace: bool = False,
    pantry_db: Database | None = None,
) -> tuple[GroceryList, KeptRecommendation]:
    """Keeps this recommendation: records it and adds its missing items to the active grocery list.

    Another recommendation already kept is a conflict unless `replace`: then its unbought items leave
    the list and this one takes its place. Keeping the same recommendation again just refreshes it
    (the "still working on it" answer).
    """
    db = pantry_db or get_pantry_db()
    wanted = recommendation_lines(sections, info.recipe_name)
    if not wanted:
        raise PantryEditError(
            "invalid",
            "There is nothing to buy for this recommendation, so there is nothing to keep.",
            "items",
        )
    async with list_write_lock():
        existing = await get_kept(db)
        if existing is not None and existing.session_id != info.session_id and not replace:
            raise PantryEditError(
                "conflict",
                f"You are already working toward {existing.recipe_name}. Replace it with {info.recipe_name}?",
                "session_id",
            )
        current = await get_grocery_list(pantry_db=db) or await _new_list(db)
        items = _all_items(current)
        if existing is not None and existing.session_id != info.session_id:
            items, _gone = _without_unbought(items)
        by_name = {i.name: i for i in items}
        for line in wanted:
            tagged = line.model_copy(update={"for_kept": True})
            have = by_name.get(line.name)
            if have is None:
                by_name[line.name] = tagged.model_copy(update={"checked": False, "stocked": False})
            else:
                by_name[line.name] = have.model_copy(update={"for_kept": True})
        saved = await _write(db, current, list(by_name.values()), current.plan)
        await db.execute("DELETE FROM kept_recommendation WHERE id = 1")
        await db.execute(
            "INSERT INTO kept_recommendation (id, session_id, recipe_id, recipe_name, servings, item_names)"
            " VALUES (1, ?, ?, ?, ?, ?)",
            (
                info.session_id,
                info.recipe_id,
                info.recipe_name,
                info.servings,
                json.dumps([i.name for i in wanted]),
            ),
        )
        kept = await get_kept(db)
        assert kept is not None
        return saved, kept


async def drop_kept(
    remove_unbought: bool = True, pantry_db: Database | None = None
) -> tuple[GroceryList | None, list[GroceryListItem]]:
    """Drops the commitment on purpose. Its items nothing was bought for leave the list (and are
    returned, for an
    undo); anything already bought stays. With no kept recommendation this is a no-op."""
    db = pantry_db or get_pantry_db()
    async with list_write_lock():
        current = await get_grocery_list(pantry_db=db)
        gone: list[GroceryListItem] = []
        saved = current
        if current is not None:
            items = _all_items(current)
            if remove_unbought:
                items, gone = _without_unbought(items)
            else:
                items = [i.model_copy(update={"for_kept": False}) for i in items]
            saved = await _write(db, current, items, current.plan)
        await db.execute("DELETE FROM kept_recommendation WHERE id = 1")
        return saved, gone


async def finish_kept(pantry_db: Database | None = None) -> GroceryList | None:
    """The recipe was cooked: the commitment is fulfilled. Its lines stay as they are (bought things
    are in the
    pantry, and what the cook used has been taken off it); they just stop being the recommendation's."""
    db = pantry_db or get_pantry_db()
    async with list_write_lock():
        current = await get_grocery_list(pantry_db=db)
        saved = current
        if current is not None:
            items = [i.model_copy(update={"for_kept": False}) for i in _all_items(current)]
            saved = await _write(db, current, items, current.plan)
        await db.execute("DELETE FROM kept_recommendation WHERE id = 1")
        return saved
