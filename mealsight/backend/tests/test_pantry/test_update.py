"""Tests for mealsight.pantry.update.update_pantry."""

from __future__ import annotations

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.update import update_pantry

_SYNONYMS = {"scallion": "green onion"}


def _item(name: str, quantity: float, category: str = "vegetable", unit: str = "count") -> PantryItemInput:
    return PantryItemInput(name=name, quantity=quantity, unit=unit, category=category)


async def test_quantity_accumulates_rather_than_replaces(pantry_db: Database) -> None:
    await update_pantry([_item("onion", 2.0)], pantry_db=pantry_db, synonym_map={})
    result = await update_pantry([_item("onion", 3.0)], pantry_db=pantry_db, synonym_map={})

    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'onion'")
    assert row is not None
    assert row["quantity"] == 5.0
    assert result.updated_count == 1
    assert result.added_count == 0


async def test_synonym_differing_names_merge_into_one_row(pantry_db: Database) -> None:
    await update_pantry([_item("scallions", 1.0)], pantry_db=pantry_db, synonym_map=_SYNONYMS)
    result = await update_pantry([_item("green onion", 1.0)], pantry_db=pantry_db, synonym_map=_SYNONYMS)

    rows = await pantry_db.fetch_all("SELECT name, quantity FROM pantry")
    assert len(rows) == 1
    assert rows[0]["name"] == "green onion"
    assert rows[0]["quantity"] == 2.0
    assert result.updated_count == 1
    assert result.added_count == 0


async def test_absent_items_survive_a_merge(pantry_db: Database) -> None:
    await update_pantry([_item("onion", 1.0), _item("garlic", 1.0)], pantry_db=pantry_db, synonym_map={})

    # A second batch mentions only onion — garlic must not be touched or removed.
    await update_pantry([_item("onion", 1.0)], pantry_db=pantry_db, synonym_map={})

    rows = await pantry_db.fetch_all("SELECT name FROM pantry")
    names = {row["name"] for row in rows}
    assert names == {"onion", "garlic"}


async def test_new_item_is_inserted_with_a_resolved_shelf_life(pantry_db: Database) -> None:
    result = await update_pantry([_item("carrot", 5.0)], pantry_db=pantry_db, synonym_map={})

    row = await pantry_db.fetch_one("SELECT estimated_shelf_days FROM pantry WHERE name = 'carrot'")
    assert row is not None
    assert row["estimated_shelf_days"] is not None
    assert result.added_count == 1
    assert result.details[0].action == "added"


async def test_stale_flagging_fires_at_the_configured_threshold(pantry_db: Database) -> None:
    await update_pantry([_item("garlic", 1.0)], pantry_db=pantry_db, synonym_map={})

    # Back-date last_seen_date past the stale threshold directly.
    stale_days = settings.stale_pantry_item_days + 1
    await pantry_db.execute(
        f"UPDATE pantry SET last_seen_date = datetime('now', '-{stale_days} days') WHERE name = 'garlic'"
    )

    # Any subsequent update_pantry call re-scans the whole pantry for staleness.
    result = await update_pantry([_item("onion", 1.0)], pantry_db=pantry_db, synonym_map={})

    flagged_names = {item.name for item in result.flagged_items}
    assert "garlic" in flagged_names
    assert "onion" not in flagged_names  # just touched — definitely not stale
    assert result.flagged_count == len(result.flagged_items)


async def test_item_just_updated_is_never_flagged_stale_even_if_it_was_before(pantry_db: Database) -> None:
    await update_pantry([_item("garlic", 1.0)], pantry_db=pantry_db, synonym_map={})
    stale_days = settings.stale_pantry_item_days + 1
    await pantry_db.execute(
        f"UPDATE pantry SET last_seen_date = datetime('now', '-{stale_days} days') WHERE name = 'garlic'"
    )

    # Re-report garlic itself in this batch — its last_seen_date gets refreshed.
    result = await update_pantry([_item("garlic", 1.0)], pantry_db=pantry_db, synonym_map={})

    flagged_names = {item.name for item in result.flagged_items}
    assert "garlic" not in flagged_names


async def _backdate(pantry_db: Database, name: str, days: int) -> None:
    await pantry_db.execute(
        "UPDATE pantry SET added_date = datetime('now', ?) WHERE name = ?", (f"-{days} days", name)
    )


async def _days_remaining(pantry_db: Database, name: str) -> int:
    from mealsight.pantry.query import get_pantry

    items = await get_pantry(freshness_filter="all", pantry_db=pantry_db)
    days = next(i.days_remaining for i in items if i.name == name)
    assert days is not None
    return days


def _seen(name: str, quantity: float, freshness: str) -> PantryItemInput:
    return PantryItemInput(
        name=name,
        quantity=quantity,
        unit="count",
        category="vegetable",
        freshness_status=freshness,
        freshness_observed=True,
    )


async def test_rephotographed_expired_item_seen_fresh_becomes_fresh_again(pantry_db: Database) -> None:
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})
    await _backdate(pantry_db, "spinach", 30)
    assert await _days_remaining(pantry_db, "spinach") < -2  # long expired, as in the stale demo pantry

    await update_pantry([_seen("spinach", 1.0, "fresh")], pantry_db=pantry_db, synonym_map={})

    assert await _days_remaining(pantry_db, "spinach") >= 0
    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'spinach'")
    assert row is not None
    assert row["quantity"] == 1.0  # replaced, not 2.0: the old batch was past its life


async def test_expired_item_with_no_freshness_observation_stays_expired(pantry_db: Database) -> None:
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})
    await _backdate(pantry_db, "spinach", 30)

    # _item() leaves freshness unobserved: the "fresh" default is not evidence.
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})

    assert await _days_remaining(pantry_db, "spinach") < -2


async def test_expired_item_seen_wilted_stays_expired(pantry_db: Database) -> None:
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})
    await _backdate(pantry_db, "spinach", 30)

    await update_pantry([_seen("spinach", 1.0, "wilted")], pantry_db=pantry_db, synonym_map={})

    assert await _days_remaining(pantry_db, "spinach") < -2


async def test_unexpired_item_seen_fresh_keeps_its_original_age(pantry_db: Database) -> None:
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})
    await _backdate(pantry_db, "spinach", 2)
    before = await _days_remaining(pantry_db, "spinach")

    await update_pantry([_seen("spinach", 1.0, "fresh")], pantry_db=pantry_db, synonym_map={})

    assert await _days_remaining(pantry_db, "spinach") == before
    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'spinach'")
    assert row is not None
    assert row["quantity"] == 2.0


async def test_unobserved_sighting_keeps_a_recorded_freshness_status(pantry_db: Database) -> None:
    await update_pantry([_seen("spinach", 1.0, "wilted")], pantry_db=pantry_db, synonym_map={})
    await update_pantry([_item("spinach", 1.0)], pantry_db=pantry_db, synonym_map={})

    row = await pantry_db.fetch_one("SELECT freshness_status FROM pantry WHERE name = 'spinach'")
    assert row is not None
    assert row["freshness_status"] == "wilted"


async def test_a_name_made_only_of_packaging_words_is_skipped_not_stored_as_a_nameless_row(
    pantry_db: Database,
) -> None:
    result = await update_pantry(
        [
            PantryItemInput(name="fresh", quantity=1, unit=None, category="other"),
            PantryItemInput(name="salt", quantity=1, unit=None, category="spice"),
        ],
        pantry_db=pantry_db,
        synonym_map={},
    )
    assert result.added_count == 1
    names = [r["name"] for r in await pantry_db.fetch_all("SELECT name FROM pantry")]
    assert names == ["salt"]


async def test_a_photo_sighting_never_writes_a_sum_the_row_cannot_hold(pantry_db: Database) -> None:
    # Defensive: the typed path refuses first, but update_pantry is shared and must not write infinity.
    item = PantryItemInput(name="flour", quantity=99_999, unit=None, category="grain")
    await update_pantry([item], pantry_db=pantry_db, synonym_map={})
    await update_pantry([item], pantry_db=pantry_db, synonym_map={})
    row = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'flour'")
    assert row is not None and row["quantity"] == 99_999
