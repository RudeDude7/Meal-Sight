"""Grocery lines and pantry rows resolve names through synonyms: editing, stocking, marking and merging.

Every other grocery test runs with no synonyms, so a name always resolves to itself and nothing proves the
resolution is used. These run through a small, EXPLICIT map (never the real one): three entries, each a
different shape of the problem.

    garbanzo      -> chickpea      what the pantry calls it vs what a recipe says
    scallion      -> green onion   a plain alternative name
    soured cream  -> sour cream    a multi-word synonym
"""

from __future__ import annotations

import pytest

from mealsight.db import get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import save_plan_grocery_list
from mealsight.pantry.grocery_edit import add_grocery_item, edit_grocery_item, remove_grocery_items
from mealsight.pantry.grocery_suggest import mark_lines_bought, stock_grocery_items
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
)

SYNONYMS = {"garbanzo": "chickpea", "scallion": "green onion", "soured cream": "sour cream"}


@pytest.fixture
async def synonyms() -> dict[str, str]:
    """The explicit map, also written into this test's own recipes database, which is where the code that
    loads synonyms for itself (the plan sync) reads them from. The isolation fixture resets the cache."""
    recipe_db = get_recipe_db()
    for synonym, canonical in SYNONYMS.items():
        await recipe_db.execute(
            "INSERT INTO ingredient_synonyms (canonical_name, synonym) VALUES (?, ?)", (canonical, synonym)
        )
    loaded = await load_synonym_map(recipe_db)
    assert loaded == SYNONYMS
    return loaded


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5)


def _sections(*names: str) -> list[GroceryListSection]:
    items = [
        GroceryListItem(
            name=n,
            quantities=[GroceryQuantity(quantity=1, unit="cup")],
            needed_for=["A"],
            importance="important",
            section="dairy",
            is_staple=False,
            verify_note=None,
        )
        for n in names
    ]
    return [GroceryListSection(section="dairy", items=items)]


def _on(saved: GroceryList) -> list[str]:
    return [i.name for s in saved.sections for i in s.items]


async def _sync(db: Database, *names: str) -> GroceryList:
    return await save_plan_grocery_list(_plan(), _sections(*names), pantry_db=db)


async def _rows(db: Database, name: str) -> int:
    row = await db.fetch_one("SELECT COUNT(*) AS n FROM pantry WHERE name = ?", (name,))
    return int(row["n"]) if row else 0


def test_the_fixture_really_changes_names_so_a_resolver_that_stops_resolving_is_caught() -> None:
    for synonym, canonical in SYNONYMS.items():
        assert resolve_canonical(normalize_ingredient(synonym), SYNONYMS) == canonical != synonym
        assert resolve_canonical(normalize_ingredient(synonym), {}) == normalize_ingredient(synonym)


# ---- stocking ------------------------------------------------------------------------------------------


async def test_a_line_bought_under_a_synonym_leaves_the_list_stays_off_and_returns_when_its_row_goes(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    first = await _sync(pantry_db, "sour cream", "onion")

    saved, result, skipped = await stock_grocery_items(
        first.id,
        [ConfirmItem(name="soured cream", quantity=1, unit="tub", category="auto")],
        pantry_db,
        synonyms,
    )

    assert skipped == [] and _on(saved) == ["onion"]  # the line "sour cream" was answered by "soured cream"
    assert result.outcomes[0].stored_name == "sour cream"
    assert await _rows(pantry_db, "sour cream") == 1 and await _rows(pantry_db, "soured cream") == 0

    held = await _sync(pantry_db, "sour cream", "onion")
    assert _on(held) == ["onion"] and held.plan is not None and held.plan.stocked == ["sour cream"]

    await pantry_db.execute("DELETE FROM pantry WHERE name = 'sour cream'")
    back = await _sync(pantry_db, "sour cream", "onion")
    assert "sour cream" in _on(back) and back.plan is not None and back.plan.stocked == []


async def test_a_line_bought_as_something_else_is_answered_by_that_row_and_only_while_it_is_held(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    """The line is "chickpea"; "tinned garbanzo" was bought for it, entered against the line as "garbanzo"."""
    first = await _sync(pantry_db, "chickpea", "onion")

    saved, result, _ = await stock_grocery_items(
        first.id,
        [
            ConfirmItem(
                name="tinned garbanzo", grocery_line="garbanzo", quantity=2, unit="can", category="auto"
            )
        ],
        pantry_db,
        synonyms,
    )

    assert _on(saved) == ["onion"]  # "garbanzo" named the line "chickpea"
    assert saved.plan is not None
    answer = result.outcomes[0].stored_name
    assert answer is not None and answer != "chickpea"  # a row of its own name, held under what was bought
    assert saved.plan.stocked == ["chickpea"] and saved.plan.stocked_as == {"chickpea": answer}

    assert "chickpea" not in _on(await _sync(pantry_db, "chickpea", "onion"))
    await pantry_db.execute("DELETE FROM pantry WHERE name = ?", (answer,))
    assert "chickpea" in _on(await _sync(pantry_db, "chickpea", "onion"))


async def test_stocking_twice_by_two_names_for_one_line_is_one_purchase(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    first = await _sync(pantry_db, "green onion")
    await stock_grocery_items(
        first.id,
        [ConfirmItem(name="scallion", quantity=1, unit="bunch", category="auto")],
        pantry_db,
        synonyms,
    )
    _, _, skipped = await stock_grocery_items(
        first.id,
        [ConfirmItem(name="green onion", quantity=1, unit="bunch", category="auto")],
        pantry_db,
        synonyms,
    )
    assert skipped == ["green onion"] and await _rows(pantry_db, "green onion") == 1


# ---- merging in the pantry -----------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["chickpeas", "garbanzo", "garbanzos"])
async def test_a_synonym_or_a_plural_merges_into_the_row_that_is_already_there(
    pantry_db: Database, synonyms: dict[str, str], typed: str
) -> None:
    await confirm_items(
        [ConfirmItem(name="chickpea", quantity=2, unit="can", category="auto")],
        pantry_db=pantry_db,
        synonym_map=synonyms,
    )

    result = await confirm_items(
        [ConfirmItem(name=typed, quantity=1, unit="can", category="auto")],
        pantry_db=pantry_db,
        synonym_map=synonyms,
    )

    assert result.outcomes[0].status == "increased" and result.outcomes[0].stored_name == "chickpea"
    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'chickpea'")
    assert row is not None and row["quantity"] == 3 and await _rows(pantry_db, typed) == 0


async def test_without_the_map_a_garbanzo_would_not_merge_which_is_what_the_fixture_prevents(
    pantry_db: Database,
) -> None:
    await confirm_items(
        [ConfirmItem(name="chickpea", quantity=2, unit="can", category="auto")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    result = await confirm_items(
        [ConfirmItem(name="garbanzo", quantity=1, unit="can", category="auto")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.outcomes[0].status == "added" and await _rows(pantry_db, "garbanzo") == 1


# ---- editing and removing a line by a synonym ----------------------------------------------------------


async def test_a_line_is_found_by_its_synonym_when_edited_and_renaming_to_a_synonym_of_a_line_conflicts(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    first = await _sync(pantry_db, "green onion", "sour cream")

    edited = await edit_grocery_item(first.id, "scallions", {"quantity": 4}, pantry_db, synonyms)
    line = next(i for s in edited.sections for i in s.items if i.name == "green onion")
    assert line.manual and line.quantities[0].quantity == 4

    renamed = await edit_grocery_item(
        first.id, "green onion", {"name": "scallion bunch"}, pantry_db, synonyms
    )
    assert "scallion bunch" in _on(renamed)  # not a synonym: an ordinary new name

    with pytest.raises(PantryEditError) as clash:
        await edit_grocery_item(first.id, "scallion bunch", {"name": "soured cream"}, pantry_db, synonyms)
    assert clash.value.code == "conflict" and "sour cream" in clash.value.message


async def test_adding_a_line_by_a_synonym_of_one_already_there_is_a_conflict_not_a_second_line(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    await _sync(pantry_db, "green onion")
    with pytest.raises(PantryEditError) as clash:
        await add_grocery_item("scallion", pantry_db=pantry_db, synonym_map=synonyms)
    assert clash.value.code == "conflict"


async def test_removing_by_a_synonym_removes_and_dismisses_the_canonical_line(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    first = await _sync(pantry_db, "green onion", "sour cream")
    removed, gone = await remove_grocery_items(
        first.id, ["scallions"], pantry_db=pantry_db, synonym_map=synonyms
    )
    assert [g.name for g in gone] == ["green onion"] and _on(removed) == ["sour cream"]
    assert removed.plan is not None and removed.plan.dismissed == ["green onion"]


# ---- marking bought from a photo -----------------------------------------------------------------------


async def test_marking_a_line_bought_by_a_synonym_follows_the_same_rule_as_stocking(
    pantry_db: Database, synonyms: dict[str, str]
) -> None:
    await confirm_items(  # the photo review already put it in the pantry, under the name the photo gave
        [ConfirmItem(name="scallion", quantity=1, unit="bunch", category="auto")],
        pantry_db=pantry_db,
        synonym_map=synonyms,
    )
    first = await _sync(pantry_db, "green onion", "onion")

    saved, bought, missing = await mark_lines_bought(first.id, ["scallions", "ghost"], pantry_db, synonyms)

    assert bought == ["green onion"] and missing == ["ghost"] and _on(saved) == ["onion"]
    assert "green onion" not in _on(await _sync(pantry_db, "green onion", "onion"))  # the pantry holds it
    await pantry_db.execute("DELETE FROM pantry WHERE name = 'green onion'")
    assert "green onion" in _on(await _sync(pantry_db, "green onion", "onion"))
