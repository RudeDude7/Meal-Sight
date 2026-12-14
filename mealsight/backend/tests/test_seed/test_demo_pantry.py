"""The demo pantry is loaded when a container starts, so a deployed demo never ages from its deploy
date.

Every test points the three database paths at a tmp folder and drops the process's cached connections
first and after, so the real data/ directory is never opened."""

from __future__ import annotations

import json
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from mealsight.config.settings import settings
from mealsight.db import close_all, get_pantry_db
from mealsight.matching.synonyms import reset_synonym_cache
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.shelf_life import reset_shelf_life_cache
from mealsight.pantry.update import update_pantry
from mealsight.seed.demo_pantry import MARKER_NAME, merged_fixture_items, refresh_demo_pantry_on_startup


@pytest.fixture
async def isolated_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Path]:
    # The synonym and shelf-life tables are cached process-wide; a cache filled from these empty tmp databases
    # must not leak into later tests that read the real ones.
    await close_all()
    reset_synonym_cache()
    reset_shelf_life_cache()
    monkeypatch.setattr(settings, "pantry_db_path", tmp_path / "pantry.db")
    monkeypatch.setattr(settings, "recipes_db_path", tmp_path / "recipes.db")
    monkeypatch.setattr(settings, "user_intelligence_db_path", tmp_path / "user_intelligence.db")
    yield tmp_path
    await close_all()
    reset_synonym_cache()
    reset_shelf_life_cache()


def _fixture_row_count() -> int:
    fixture = json.loads(settings.demo_pantry_fixture_path.read_text())
    return len(merged_fixture_items(fixture, {}))


async def _pantry_names() -> list[str]:
    return sorted(item.name for item in await get_pantry(pantry_db=get_pantry_db()))


def test_the_fixture_holds_no_dates_so_nothing_is_baked_in() -> None:
    text = settings.demo_pantry_fixture_path.read_text().lower()
    assert "added_date" not in text and "last_seen" not in text and "expir" not in text


def test_the_reset_is_off_by_default() -> None:
    # A developer's own pantry is never replaced just because the API started.
    assert settings.demo_reset_on_startup is False


async def test_a_cold_start_loads_a_pantry_with_nothing_expired(isolated_data: Path) -> None:
    assert await refresh_demo_pantry_on_startup() == "reset"
    assert (isolated_data / MARKER_NAME).exists()

    pantry = await get_pantry(pantry_db=get_pantry_db())
    assert len(pantry) > 0
    # Stamped at startup: every item still has its whole shelf life, not a day less.
    assert all(
        item.days_remaining is None or item.days_remaining >= item.estimated_shelf_days for item in pantry
    )
    assert not [i.name for i in pantry if i.days_remaining is not None and i.days_remaining <= 0]


async def test_a_restart_of_the_same_container_keeps_what_a_visitor_added(isolated_data: Path) -> None:
    await refresh_demo_pantry_on_startup()
    await update_pantry([PantryItemInput(name="dragonfruit", quantity=1, unit="count", category="fruit")])
    await close_all()

    assert await refresh_demo_pantry_on_startup() == "kept"
    assert "dragonfruit" in await _pantry_names()


async def test_an_old_marker_means_the_pantry_is_refreshed(isolated_data: Path) -> None:
    await refresh_demo_pantry_on_startup()
    await update_pantry([PantryItemInput(name="dragonfruit", quantity=1, unit="count", category="fruit")])
    await close_all()
    marker = isolated_data / MARKER_NAME
    stale = time.time() - (settings.demo_reset_keep_hours + 1) * 3600
    os.utime(marker, (stale, stale))

    assert await refresh_demo_pantry_on_startup() == "reset"
    assert "dragonfruit" not in await _pantry_names()


async def test_a_missing_fixture_does_not_stop_the_app_from_starting(
    isolated_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "demo_pantry_fixture_path", isolated_data / "nope.json")
    assert await refresh_demo_pantry_on_startup() == "failed"
    assert not (isolated_data / MARKER_NAME).exists()  # so the next start tries again


async def test_the_reset_loads_exactly_the_fixture(isolated_data: Path) -> None:
    await refresh_demo_pantry_on_startup()
    assert len(await _pantry_names()) == _fixture_row_count()


async def test_a_fresh_demo_pantry_shows_full_half_and_nearly_empty_amounts(isolated_data: Path) -> None:
    await refresh_demo_pantry_on_startup()
    by_name = {item.name: item for item in await get_pantry(pantry_db=get_pantry_db())}

    fractions = {name: item.fullness for name, item in by_name.items() if item.fullness is not None}
    assert fractions["olive oil"] == 1.0
    assert fractions["all purpose flour"] == 0.5
    assert fractions["cumin"] is not None and fractions["cumin"] < 0.15
    # Quantities are the fixture's, so the pantry the evaluation baseline hashes is unchanged.
    assert by_name["olive oil"].quantity == 1


async def test_the_evaluation_reset_loads_the_pantry_without_amounts(isolated_data: Path) -> None:
    from mealsight.seed.demo_pantry import load_demo_pantry

    await load_demo_pantry(with_amounts=False)
    assert [i.name for i in await get_pantry(pantry_db=get_pantry_db()) if i.fullness is not None] == []
