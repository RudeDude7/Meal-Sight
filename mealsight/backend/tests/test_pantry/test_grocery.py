"""Tests for mealsight.pantry.grocery: create_grocery_list and
get_grocery_list."""

from __future__ import annotations

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.grocery import (
    STAPLE_ITEMS,
    create_grocery_list,
    get_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.models import GroceryQuantity, MissingIngredientInput, RecipeMissingIngredients

_SYNONYMS = {"scallion": "green onion"}


def _recipe(recipe_id: str, name: str, ingredients: list[MissingIngredientInput]) -> RecipeMissingIngredients:
    return RecipeMissingIngredients(recipe_id=recipe_id, recipe_name=name, missing_ingredients=ingredients)


async def _seed_shelf_life(pantry_db: Database) -> None:
    for item_name, category in [
        ("garlic", "vegetable"),
        ("chicken", "protein"),
        ("milk", "dairy"),
        ("flour", "condiment"),  # deliberately not "grain" — proves section comes from the reference row
    ]:
        await pantry_db.execute(
            "INSERT INTO shelf_life_reference (item_name, category) VALUES (?, ?)", (item_name, category)
        )


async def test_duplicate_ingredients_across_recipes_collapse_to_one_line_with_combined_quantity(
    pantry_db: Database,
) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="garlic", quantity=2, unit="clove", importance="important")],
        ),
        _recipe(
            "2",
            "Recipe B",
            [MissingIngredientInput(name="garlic", quantity=3, unit="clove", importance="critical")],
        ),
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    all_items = [item for section in result.sections for item in section.items]
    assert len(all_items) == 1
    garlic = all_items[0]
    assert garlic.name == "garlic"
    assert garlic.quantities == [GroceryQuantity(quantity=5.0, unit="clove")]
    assert set(garlic.needed_for) == {"Recipe A", "Recipe B"}
    assert garlic.importance == "critical"  # the more critical of the two recipes' requests wins


async def test_mismatched_units_stay_separate_rather_than_being_summed(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="milk", quantity=1, unit="cup", importance="important")],
        ),
        _recipe(
            "2",
            "Recipe B",
            [MissingIngredientInput(name="milk", quantity=1, unit="l", importance="important")],
        ),
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    all_items = [item for section in result.sections for item in section.items]
    milk = next(item for item in all_items if item.name == "milk")
    assert len(milk.quantities) == 2
    units = {q.unit for q in milk.quantities}
    assert units == {"cup", "l"}


async def test_staples_get_the_verify_flag(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    staple_name = next(iter(STAPLE_ITEMS))
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name=staple_name, quantity=1, unit="count", importance="optional")],
        )
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    all_items = [item for section in result.sections for item in section.items]
    assert all_items[0].is_staple is True
    assert all_items[0].verify_note is not None


async def test_non_staple_item_has_no_verify_flag(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="chicken", quantity=1, unit="lb", importance="critical")],
        )
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    all_items = [item for section in result.sections for item in section.items]
    assert all_items[0].is_staple is False
    assert all_items[0].verify_note is None


async def test_section_grouping_is_correct(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [
                MissingIngredientInput(name="garlic", quantity=1, unit="clove", importance="important"),
                MissingIngredientInput(name="chicken", quantity=1, unit="lb", importance="critical"),
                MissingIngredientInput(name="milk", quantity=1, unit="cup", importance="important"),
                MissingIngredientInput(name="flour", quantity=1, unit="cup", importance="important"),
                MissingIngredientInput(name="unobtainium", quantity=1, unit="count", importance="optional"),
            ],
        )
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    section_by_item = {item.name: section.section for section in result.sections for item in section.items}
    assert section_by_item["garlic"] == "produce"  # vegetable -> produce
    assert section_by_item["chicken"] == "protein"
    assert section_by_item["milk"] == "dairy"
    assert section_by_item["flour"] == "pantry"  # seeded as category "condiment" -> pantry
    assert section_by_item["unobtainium"] == "other"  # no shelf_life_reference row at all


async def test_synonym_differing_names_deduplicate_in_the_grocery_list(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="scallions", quantity=1, unit="bunch", importance="important")],
        ),
        _recipe(
            "2",
            "Recipe B",
            [MissingIngredientInput(name="green onion", quantity=1, unit="bunch", importance="important")],
        ),
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map=_SYNONYMS)

    all_items = [item for section in result.sections for item in section.items]
    assert len(all_items) == 1
    assert all_items[0].name == "green onion"
    assert all_items[0].quantities[0].quantity == 2.0


async def test_created_list_is_persisted_and_reloadable(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="garlic", quantity=2, unit="clove", importance="important")],
        )
    ]

    created = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})
    reloaded = await get_grocery_list(list_id=created.id, pantry_db=pantry_db)

    assert reloaded is not None
    assert reloaded.id == created.id
    assert reloaded.status == "active"
    assert reloaded.sections == created.sections


async def test_get_grocery_list_defaults_to_the_most_recent_active_list(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="garlic", quantity=1, unit="clove", importance="important")],
        )
    ]
    await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})
    second = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    most_recent = await get_grocery_list(pantry_db=pantry_db)

    assert most_recent is not None
    assert most_recent.id == second.id


async def test_get_grocery_list_with_no_lists_returns_none(pantry_db: Database) -> None:
    result = await get_grocery_list(pantry_db=pantry_db)
    assert result is None


async def test_get_grocery_list_unknown_id_returns_none(pantry_db: Database) -> None:
    result = await get_grocery_list(list_id=999, pantry_db=pantry_db)
    assert result is None


async def test_set_grocery_item_checked_marks_the_item(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name="garlic", quantity=1, unit="clove", importance="important")],
        )
    ]
    created = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    updated = await set_grocery_item_checked(
        created.id, "garlic", checked=True, pantry_db=pantry_db, synonym_map={}
    )

    assert updated is not None
    all_items = [item for section in updated.sections for item in section.items]
    assert all_items[0].checked is True

    reloaded = await get_grocery_list(list_id=created.id, pantry_db=pantry_db)
    assert reloaded is not None
    assert reloaded.sections[0].items[0].checked is True


@pytest.mark.parametrize("staple", sorted(STAPLE_ITEMS))
async def test_every_staple_reaches_the_list_flagged_not_dropped(pantry_db: Database, staple: str) -> None:
    """A staple is flagged to verify; it is never removed. A user with none of it must see it."""
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Recipe A",
            [MissingIngredientInput(name=staple, quantity=None, unit=None, importance="important")],
        )
    ]

    result = await create_grocery_list(recipes, pantry_db=pantry_db, synonym_map={})

    items = {item.name: item for section in result.sections for item in section.items}
    assert staple in items
    assert items[staple].is_staple is True
    assert items[staple].verify_note is not None
    assert items[staple].covered_note is None


async def test_a_covered_line_keeps_its_note_only_when_every_recipe_has_it_covered(
    pantry_db: Database,
) -> None:
    await _seed_shelf_life(pantry_db)
    note = "Covered by the olive oil in your pantry (3:4)."

    def line(covered: str | None) -> MissingIngredientInput:
        return MissingIngredientInput(
            name="butter", quantity=None, unit=None, importance="important", covered_note=covered
        )

    both_covered = await create_grocery_list(
        [_recipe("1", "A", [line(note)]), _recipe("2", "B", [line(note)])],
        pantry_db=pantry_db,
        synonym_map={},
    )
    one_truly_missing = await create_grocery_list(
        [_recipe("1", "A", [line(note)]), _recipe("2", "B", [line(None)])],
        pantry_db=pantry_db,
        synonym_map={},
    )

    only = [i for s in both_covered.sections for i in s.items]
    assert [i.covered_note for i in only] == [note]
    mixed = [i for s in one_truly_missing.sections for i in s.items]
    assert [i.covered_note for i in mixed] == [None]


async def test_flour_keeps_its_staple_flag_after_synonym_resolution(pantry_db: Database) -> None:
    """The synonym table turns "flour" into "all purpose flour"; the flag must survive that."""
    await _seed_shelf_life(pantry_db)
    recipes = [
        _recipe(
            "1",
            "Pierogi",
            [MissingIngredientInput(name="Flour", quantity=None, unit=None, importance="important")],
        )
    ]

    result = await create_grocery_list(
        recipes, pantry_db=pantry_db, synonym_map={"flour": "all purpose flour"}
    )

    item = next(i for section in result.sections for i in section.items)
    assert item.name == "all purpose flour"
    assert item.is_staple is True and item.verify_note is not None


async def test_a_dated_list_says_which_days_each_line_serves(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)

    def entry(recipe_id: str, name: str, day: str) -> RecipeMissingIngredients:
        return RecipeMissingIngredients(
            recipe_id=recipe_id,
            recipe_name=name,
            day=day,
            missing_ingredients=[
                MissingIngredientInput(name="garlic", quantity=None, unit=None, importance="important")
            ],
        )

    result = await create_grocery_list(
        [entry("1", "Monday dish", "2026-12-15"), entry("2", "Friday dish", "2026-12-19")],
        pantry_db=pantry_db,
        synonym_map={},
    )

    item = next(i for section in result.sections for i in section.items)
    assert item.needed_on == ["2026-12-15", "2026-12-19"]
    assert item.needed_for == ["Monday dish", "Friday dish"]


async def test_an_undated_list_has_no_days(pantry_db: Database) -> None:
    await _seed_shelf_life(pantry_db)
    recipe = _recipe(
        "1", "A", [MissingIngredientInput(name="garlic", quantity=None, unit=None, importance="important")]
    )

    result = await create_grocery_list([recipe], pantry_db=pantry_db, synonym_map={})

    assert next(i for s in result.sections for i in s.items).needed_on == []


async def test_a_list_built_without_persisting_writes_nothing_and_does_not_become_the_active_list(
    pantry_db: Database,
) -> None:
    await _seed_shelf_life(pantry_db)
    line = MissingIngredientInput(name="garlic", quantity=None, unit=None, importance="important")
    first = await create_grocery_list([_recipe("1", "A", [line])], pantry_db=pantry_db, synonym_map={})

    plan = await create_grocery_list(
        [_recipe("2", "Plan", [line])], pantry_db=pantry_db, synonym_map={}, persist=False
    )

    assert (plan.id, plan.status) == (0, "plan")
    active = await get_grocery_list(pantry_db=pantry_db)
    assert active is not None and active.id == first.id  # the recommendation's list is still the active one
    count = await pantry_db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists")
    assert count is not None and count["n"] == 1


async def test_water_stays_in_the_grocery_data_tagged_not_deleted(pantry_db: Database) -> None:
    recipes = [
        RecipeMissingIngredients(
            recipe_id="1",
            recipe_name="Soup",
            missing_ingredients=[
                MissingIngredientInput(name="water", quantity=2, unit="cup", importance="important"),
                MissingIngredientInput(name="leek", quantity=1, unit=None, importance="important"),
            ],
        )
    ]

    result = await create_grocery_list(recipes, pantry_db, {}, persist=False)

    items = {i["name"]: i for s in result.model_dump(mode="json")["sections"] for i in s["items"]}
    assert items["water"]["assumed_available"] is True
    assert items["leek"]["assumed_available"] is False


async def test_a_countable_line_totals_to_a_whole_number_but_weights_and_volumes_do_not(
    pantry_db: Database,
) -> None:
    recipes = [
        _recipe(
            "1",
            "A",
            [
                MissingIngredientInput(name="carrot", quantity=0.25, unit=None, importance="important"),
                MissingIngredientInput(name="egg", quantity=1.25, unit="count", importance="important"),
                MissingIngredientInput(name="cacao", quantity=0.75, unit="tbsp", importance="optional"),
                MissingIngredientInput(name="mozzarella", quantity=18, unit="g", importance="optional"),
            ],
        ),
        _recipe(
            "2",
            "B",
            [
                MissingIngredientInput(name="egg", quantity=1.25, unit="count", importance="important"),
                MissingIngredientInput(name="carrot", quantity=0.1, unit=None, importance="important"),
            ],
        ),
    ]

    result = await create_grocery_list(recipes, pantry_db, {}, persist=False)

    by_name = {i.name: i for s in result.sections for i in s.items}
    assert by_name["carrot"].quantities[0].quantity == 1  # 0.35 of a carrot is a carrot
    assert by_name["egg"].quantities[0].quantity == 3  # 2.5 eggs is three
    assert by_name["carrot"].quantity_text == "1 carrot" and by_name["egg"].quantity_text == "3 eggs"
    assert by_name["cacao"].quantities[0].quantity == 0.75  # measured amounts are left alone
    assert by_name["mozzarella"].quantities[0].quantity == 18
