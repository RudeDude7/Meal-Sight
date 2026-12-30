"""A row that fails inside the database is reported in a sentence, not as the database's own error."""

from __future__ import annotations

import sqlite3

import pytest

from mealsight.db.connection import Database
from mealsight.pantry import capture
from mealsight.pantry.capture import ConfirmItem, confirm_items

_S: dict[str, str] = {}


async def test_an_item_that_fails_to_save_is_reported_without_the_database_text(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_a: object, **_k: object) -> None:
        raise sqlite3.OperationalError("database is locked: /srv/mealsight/data/pantry.db")

    monkeypatch.setattr(capture, "_confirm_one", broken)

    result = await confirm_items(
        [ConfirmItem(name="rice", quantity=1, unit="bag", category="grain")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    assert [(o.status, o.error) for o in result.outcomes] == [("failed", "That item could not be saved.")]
