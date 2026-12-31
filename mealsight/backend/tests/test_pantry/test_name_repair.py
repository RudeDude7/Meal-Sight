"""repair_pantry_keys puts back a key an older normalizer damaged, from the text the person typed."""

from __future__ import annotations

from datetime import date

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.name_repair import repair_pantry_keys
from mealsight.pantry.update import update_pantry

TODAY = date(2026, 12, 12)


async def _damage(db: Database, name: str, display: str, key_before: str) -> None:
    """What the old normalizer stored: the typed text survives in display_name, the key is damaged."""
    await confirm_items([ConfirmItem(name=display, quantity=1)], pantry_db=db, synonym_map={}, today=TODAY)
    await db.execute("UPDATE pantry SET name = ? WHERE name = ?", (key_before, name))


async def _names(db: Database) -> set[str]:
    return {str(r["name"]) for r in await db.fetch_all("SELECT name FROM pantry")}


async def test_a_damaged_key_is_recomputed_from_what_was_typed(pantry_db: Database) -> None:
    await _damage(pantry_db, "creme fraiche", "Crème fraîche", "cr me fra che")
    assert await _names(pantry_db) == {"cr me fra che"}
    outcome = await repair_pantry_keys(pantry_db, {})
    assert outcome == {"repaired": ["creme fraiche"], "collisions": []}
    assert await _names(pantry_db) == {"creme fraiche"}


async def test_a_second_run_changes_nothing(pantry_db: Database) -> None:
    await _damage(pantry_db, "jalapeno", "jalapeño", "jalape o")
    await repair_pantry_keys(pantry_db, {})
    assert await repair_pantry_keys(pantry_db, {}) == {"repaired": [], "collisions": []}


async def test_a_key_another_row_already_holds_is_reported_and_left_alone(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="jalapeno", quantity=1)], pantry_db=pantry_db, synonym_map={}, today=TODAY
    )
    await confirm_items(
        [ConfirmItem(name="Jalapeño", quantity=1)], pantry_db=pantry_db, synonym_map={}, today=TODAY
    )
    # both typings merged into one row under the new key, so stage the old damage as a second row
    await pantry_db.execute(
        "INSERT INTO pantry (name, quantity, category, display_name) "
        "VALUES ('jalape o', 1, 'produce', 'Jalapeño')"
    )
    outcome = await repair_pantry_keys(pantry_db, {})
    assert outcome["repaired"] == [] and outcome["collisions"] == ["Jalapeño"]
    assert await _names(pantry_db) == {"jalapeno", "jalape o"}


async def test_a_healthy_pantry_is_not_touched(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="Sweet Potatoes", quantity=1), ConfirmItem(name="egg", quantity=2)],
        pantry_db=pantry_db,
        synonym_map={},
        today=TODAY,
    )
    before = await pantry_db.fetch_all("SELECT * FROM pantry ORDER BY id")
    assert await repair_pantry_keys(pantry_db, {}) == {"repaired": [], "collisions": []}
    assert [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry ORDER BY id")] == [
        dict(r) for r in before
    ]


async def test_a_photo_item_shows_the_models_accent_when_it_is_the_same_ingredient(
    pantry_db: Database,
) -> None:
    from mealsight.pantry.models import PantryItemInput as Item

    await update_pantry(
        [Item(name="demi creme", quantity=1, unit="count", category="dairy", vision_text="demi-crème")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    row = await pantry_db.fetch_one("SELECT name, display_name, vision_text FROM pantry")
    assert row is not None
    assert (row["name"], row["display_name"], row["vision_text"]) == (
        "demi creme",
        "demi-crème",
        "demi-crème",
    )


async def test_a_key_that_differs_from_plain_typed_text_for_another_reason_is_not_touched(
    pantry_db: Database,
) -> None:
    # "Scallions" is stored under its canonical "green onion": a legitimate difference, not damage.
    await confirm_items(
        [ConfirmItem(name="Scallions", quantity=1)],
        pantry_db=pantry_db,
        synonym_map={"scallion": "green onion"},
        today=TODAY,
    )
    assert await _names(pantry_db) == {"green onion"}
    assert await repair_pantry_keys(pantry_db, {"scallion": "green onion"}) == {
        "repaired": [],
        "collisions": [],
    }
    assert await _names(pantry_db) == {"green onion"}


async def test_a_photo_that_adds_to_an_item_reports_what_it_held_before_and_its_unit(
    pantry_db: Database,
) -> None:
    from mealsight.pantry.models import PantryItemInput as Item

    first = await update_pantry(
        [Item(name="tomato", quantity=2, unit="count", category="vegetable")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    again = await update_pantry(
        [Item(name="tomato", quantity=3, unit="count", category="vegetable")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    (added,) = first.details
    (updated,) = again.details
    assert (added.action, added.quantity_after, added.unit) == ("added", 2.0, "count")
    assert (updated.action, updated.quantity_before, updated.quantity_after, updated.unit) == (
        "updated",
        2.0,
        5.0,
        "count",
    )


async def test_the_amounts_a_photo_reports_read_in_agreement_with_their_count(pantry_db: Database) -> None:
    from mealsight.pantry.models import PantryItemInput as Item

    await update_pantry(
        [Item(name="chicken", quantity=2, unit="pieces", category="meat")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    again = await update_pantry(
        [Item(name="chicken", quantity=-1 + 2, unit="pieces", category="meat")],
        pantry_db=pantry_db,
        synonym_map={},
    )
    (updated,) = again.details
    assert updated.quantity_before_text == "2 pieces" and updated.quantity_text == "3 pieces"
    single = await update_pantry(
        [Item(name="lemon", quantity=1, unit="pieces", category="fruit")], pantry_db=pantry_db, synonym_map={}
    )
    assert single.details[0].quantity_text == "1 piece"  # "1 pieces" was the bug


async def test_a_key_the_modifier_rules_now_write_differently_is_recomputed(pantry_db: Database) -> None:
    """ "Ground ginger" used to be stored as "ginger"; the rules now keep them apart."""
    await confirm_items(
        [ConfirmItem(name="Ground ginger", quantity=1)], pantry_db=pantry_db, synonym_map={}, today=TODAY
    )
    await pantry_db.execute("UPDATE pantry SET name = 'ginger' WHERE display_name = 'Ground ginger'")
    assert await repair_pantry_keys(pantry_db, {}) == {"repaired": ["ground ginger"], "collisions": []}


async def test_a_row_with_no_typed_text_is_recomputed_from_its_own_key(pantry_db: Database) -> None:
    await pantry_db.execute(
        "INSERT INTO pantry (name, quantity, category) VALUES ('strawberry in', 1, 'fruit')"
    )
    assert await repair_pantry_keys(pantry_db, {}) == {"repaired": ["strawberry"], "collisions": []}
