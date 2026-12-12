"""Remembered corrections for hedged vision output: made on rename, applied when a photo is read, undoable."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.aliases import forget_alias, list_aliases, load_alias_map, record_correction
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import edit_pantry_item
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.update import update_pantry
from mealsight.perception.processor import analyze_fridge_photo, to_pantry_item_inputs
from tests.test_perception.conftest import FakeVisionProvider, make_jpeg_bytes

SYN: dict[str, str] = {}
TODAY = date(2026, 12, 12)


def _vision(*names: str) -> str:
    items = [
        {"name": n, "quantity": 1.0, "unit": "pack", "freshness": None, "confidence": "high"} for n in names
    ]
    return json.dumps(
        {"identified_items": items, "total_items_found": len(items), "photo_quality": "ok", "notes": None}
    )


async def _scan(monkeypatch: pytest.MonkeyPatch, db: Database, *names: str) -> Any:
    provider = FakeVisionProvider(text=_vision(*names))
    monkeypatch.setattr("mealsight.perception.processor.get_vision_provider", lambda: provider)
    return await analyze_fridge_photo(make_jpeg_bytes(), pantry_db=db, synonym_map=SYN)


async def _home_write(db: Database, perception: Any) -> None:
    await update_pantry(to_pantry_item_inputs(perception), pantry_db=db, synonym_map=SYN)


async def _row_id(db: Database, name: str) -> int:
    row = await db.fetch_one("SELECT id FROM pantry WHERE name = ?", (name,))
    assert row is not None, name
    return int(row["id"])


async def test_two_unidentified_items_get_distinct_names_and_keep_vision_text(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    perception = await _scan(monkeypatch, pantry_db, "unspecified meat", "meat unspecified type", "salmon")
    assert [i.name for i in perception.identified_items] == [
        "unidentified meat 1",
        "unidentified meat 2",
        "salmon",
    ]
    await _home_write(pantry_db, perception)
    rows = {r["name"]: r for r in await pantry_db.fetch_all("SELECT * FROM pantry")}
    assert rows["unidentified meat 2"]["vision_text"] == "meat unspecified type"
    assert rows["unidentified meat 2"]["vision_uncertain"] == 1
    assert rows["salmon"]["vision_uncertain"] == 0


async def test_rename_is_remembered_and_applied_to_the_next_scan(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    await _home_write(pantry_db, await _scan(monkeypatch, pantry_db, "meat likely pork"))
    await edit_pantry_item(await _row_id(pantry_db, "meat likely pork"), {"name": "ham"}, pantry_db, SYN)
    assert await load_alias_map(pantry_db) == {"meat pork": "ham"}

    again = await _scan(monkeypatch, pantry_db, "meat likely pork")
    item = again.identified_items[0]
    assert (item.name, item.corrected_from, item.vision_text) == (
        "ham",
        "meat likely pork",
        "meat likely pork",
    )


async def test_renamed_twice_the_latest_wins_and_both_are_in_the_history(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    await _home_write(pantry_db, await _scan(monkeypatch, pantry_db, "meat likely pork"))
    row = await _row_id(pantry_db, "meat likely pork")
    await edit_pantry_item(row, {"name": "ham"}, pantry_db, SYN)
    await edit_pantry_item(row, {"name": "bacon"}, pantry_db, SYN)
    assert await load_alias_map(pantry_db) == {"meat pork": "bacon"}
    history = await pantry_db.fetch_all("SELECT name, action FROM pantry_alias_history ORDER BY id")
    assert [(h["name"], h["action"]) for h in history] == [("ham", "set"), ("bacon", "set")]


async def test_renaming_back_to_what_vision_said_forgets_the_alias(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    await _home_write(pantry_db, await _scan(monkeypatch, pantry_db, "meat likely pork"))
    row = await _row_id(pantry_db, "meat likely pork")
    await edit_pantry_item(row, {"name": "ham"}, pantry_db, SYN)
    await edit_pantry_item(row, {"name": "meat likely pork"}, pantry_db, SYN)
    assert await load_alias_map(pantry_db) == {}
    assert (await _scan(monkeypatch, pantry_db, "meat likely pork")).identified_items[0].name == (
        "meat likely pork"
    )


async def test_generic_and_plain_names_never_become_aliases(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    await _home_write(pantry_db, await _scan(monkeypatch, pantry_db, "meat unspecified type", "tomato"))
    await edit_pantry_item(await _row_id(pantry_db, "unidentified meat"), {"name": "beef"}, pantry_db, SYN)
    await edit_pantry_item(await _row_id(pantry_db, "tomato"), {"name": "red pepper"}, pantry_db, SYN)
    assert await load_alias_map(pantry_db) == {}


async def test_a_correction_made_in_the_capture_flow_is_remembered_and_visible_on_the_next_scan(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    first = await _scan(monkeypatch, pantry_db, "meat look like ham or pork")
    shown = first.identified_items[0]
    result = await confirm_items(
        [ConfirmItem(name="ham", quantity=1, unit="pack", category="protein", vision_text=shown.vision_text)],
        pantry_db=pantry_db,
        synonym_map=SYN,
        today=TODAY,
    )
    assert result.added_count == 1
    row = await pantry_db.fetch_one("SELECT vision_text, vision_uncertain FROM pantry WHERE name = 'ham'")
    assert row is not None and row["vision_text"] == "meat look like ham or pork" and row["vision_uncertain"]
    second = await _scan(monkeypatch, pantry_db, "meat look like ham or pork")
    assert second.identified_items[0].name == "ham"
    assert second.identified_items[0].corrected_from == "meat look like ham or pork"


async def test_aliases_can_be_listed_and_forgotten_and_never_touch_the_recipe_synonyms(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    assert await record_correction(pantry_db, "meat likely pork", "ham", SYN) == "set"
    assert await record_correction(pantry_db, "meat likely pork", "ham", SYN) == "unchanged"
    listed = await list_aliases(pantry_db)
    assert [(a.vision_text, a.name) for a in listed] == [("meat likely pork", "ham")]
    assert await forget_alias(pantry_db, "meat pork") is True
    assert await forget_alias(pantry_db, "meat pork") is False
    assert (await _scan(monkeypatch, pantry_db, "meat likely pork")).identified_items[0].name == (
        "meat likely pork"
    )
    assert SYN == {}, "the synonym map is read-only to this feature"


async def test_a_merge_does_not_apply_an_alias(pantry_db: Database) -> None:
    """update_pantry resolves names exactly as before: an alias only ever acts when a photo is read."""
    await record_correction(pantry_db, "meat likely pork", "ham", SYN)
    await update_pantry(
        [PantryItemInput(name="meat likely pork", quantity=1, unit="pack", category="protein")],
        pantry_db=pantry_db,
        synonym_map=SYN,
    )
    names = {r["name"] for r in await pantry_db.fetch_all("SELECT name FROM pantry")}
    assert names == {"meat likely pork"}


async def test_a_reworded_reading_of_the_same_thing_finds_the_alias_but_a_different_reading_does_not(
    monkeypatch: pytest.MonkeyPatch, pantry_db: Database
) -> None:
    await record_correction(pantry_db, "packaged meat (looks like beef or pork)", "ham", SYN)
    same = await _scan(monkeypatch, pantry_db, "meat look like pork or beef")
    other = await _scan(monkeypatch, pantry_db, "meat likely pork")
    assert same.identified_items[0].name == "ham"
    assert other.identified_items[0].name == "meat likely pork"
