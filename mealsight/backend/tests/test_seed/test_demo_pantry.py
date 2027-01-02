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


@pytest.mark.parametrize("with_amounts", [True, False])
async def test_a_demo_reset_produces_rows_that_satisfy_the_container_rule(
    isolated_data: Path, with_amounts: bool
) -> None:
    from mealsight.pantry.amounts import amounts_problems
    from mealsight.seed.demo_pantry import load_demo_pantry

    await load_demo_pantry(with_amounts=with_amounts)

    rows = [dict(r) for r in await get_pantry_db().fetch_all("SELECT * FROM pantry")]
    assert len(rows) == _fixture_row_count()
    assert [(r["name"], amounts_problems(r)) for r in rows if amounts_problems(r)] == []
    assert len({r["name"] for r in rows}) == len(rows)
    assert sum(r["package_amount"] is not None for r in rows) == (45 if with_amounts else 0)


async def test_a_demo_amount_that_would_change_the_container_count_is_skipped_not_stored(
    isolated_data: Path, tmp_path: Path
) -> None:
    from mealsight.seed.demo_pantry import load_demo_pantry

    fixture = json.loads(settings.demo_pantry_fixture_path.read_text())
    bad = tmp_path / "fx" / "demo_pantry.json"
    bad.parent.mkdir()
    bad.write_text(json.dumps(fixture))
    # Two bottles' worth in a one-bottle row (remaining above the size), a unit that is not g or ml, and a
    # row that is not a single container: none may be stored, the rest of the pantry loads as usual.
    (bad.parent / "demo_pantry_amounts.json").write_text(
        json.dumps(
            {
                "items": {
                    "olive oil": {"size": 500, "unit": "ml", "remaining": 900},
                    "honey": {"size": 340, "unit": "oz", "remaining": 100},
                }
            }
        )
    )

    await load_demo_pantry(fixture_path=bad, with_amounts=True)

    rows = await get_pantry_db().fetch_all(
        "SELECT name, package_amount FROM pantry WHERE package_amount IS NOT NULL"
    )
    assert [dict(r) for r in rows] == []


async def test_a_demo_pantry_that_breaks_the_rule_is_reported_with_the_rows_not_seeded_silently(
    isolated_data: Path,
) -> None:
    from mealsight.seed.demo_pantry import _require_rule, load_demo_pantry

    await load_demo_pantry()  # applies the schemas (and so the triggers) to the isolated database
    db = get_pantry_db()
    await db.execute("DROP TRIGGER pantry_rule_on_insert")
    await db.execute("DROP TRIGGER pantry_rule_on_update")
    await db.execute("DELETE FROM pantry")
    await db.execute("INSERT INTO pantry (name, quantity, category) VALUES ('thyme', 0, 'spice')")

    with pytest.raises(RuntimeError, match="thyme"):
        await _require_rule(db)


# ---- the TEST SESSION state ----------------------------------------------------------------------------


async def _session_rows() -> list[dict[str, object]]:
    from mealsight.seed.demo_pantry import load_demo_pantry

    await load_demo_pantry(session=True)
    return [dict(r) for r in await get_pantry_db().fetch_all("SELECT * FROM pantry ORDER BY id")]


async def test_a_test_session_pantry_sizes_the_rows_a_recipe_can_draw_from(isolated_data: Path) -> None:
    import json

    from mealsight.pantry.amounts import amounts_problems

    rows = await _session_rows()
    wanted = json.loads(settings.demo_pantry_fixture_path.with_name("demo_pantry_amounts.json").read_text())[
        "items"
    ]

    tracked = {str(r["name"]) for r in rows if r["package_amount"] is not None}
    assert len(wanted) == 45 and len(tracked) == 45
    assert {"butter", "garlic", "olive oil", "sugar", "all purpose flour", "milk"} <= tracked
    assert [
        (r["name"], amounts_problems(r)) for r in rows if amounts_problems(r)
    ] == []  # and the triggers took every row
    assert len(rows) == _fixture_row_count()  # the renamed garbled name is a row of its own


async def test_a_test_session_pantry_keeps_the_counts_the_fixture_says(isolated_data: Path) -> None:
    from mealsight.seed.demo_pantry import load_demo_pantry

    session = {str(r["name"]): r["quantity"] for r in await _session_rows()}
    await load_demo_pantry(with_amounts=False)
    plain = {str(r["name"]): r["quantity"] for r in await get_pantry_db().fetch_all("SELECT * FROM pantry")}

    changed = {n for n in plain if n in session and plain[n] != session[n]}
    # only the mixed-size row (a recorded count averaged from two sizes)
    assert changed == {"brown sugar"}


async def test_a_test_session_pantry_has_freshness_an_unknown_quantity_and_mixed_sizes(
    isolated_data: Path,
) -> None:
    from datetime import datetime, timedelta

    rows = {str(r["name"]): r for r in await _session_rows()}
    today = datetime.now().astimezone().date()  # the tester's own clock, as the loader uses

    printed = {n: str(r["expiry_date"]) for n, r in rows.items() if r["expiry_source"] == "printed"}
    assert printed["strawberry"] < today.isoformat()  # one already expired
    soon = {
        n for n, d in printed.items() if today.isoformat() <= d <= (today + timedelta(days=3)).isoformat()
    }
    assert {"milk", "yogurt", "lettuce"} <= soon  # inside the 3-day window
    assert (
        sum(r["expiry_source"] == "estimated" for r in rows.values()) > 60
    )  # most rows have no printed date
    assert str(rows["rice"]["last_seen_date"]) < str(rows["tomato"]["last_seen_date"])  # unseen for weeks
    unknown = rows["sugar granulated"]
    assert unknown["quantity"] is None and unknown["package_amount"] is None
    mixed = rows["brown sugar"]
    assert (mixed["sizes_differ"], mixed["quantity"], mixed["package_amount"]) == (1, 2.0, 750.0)
    assert mixed["remaining_amount"] == 900.0


async def test_a_test_session_pantry_has_no_test_rows_and_does_nothing_a_tester_should_do(
    isolated_data: Path,
) -> None:
    rows = await _session_rows()
    db = get_pantry_db()

    assert [r["name"] for r in rows if str(r["name"]).lower().startswith("test")] == []
    assert await db.fetch_all("SELECT 1 FROM grocery_lists") == []
    assert await db.fetch_all("SELECT 1 FROM consumption_log") == []
    assert await db.fetch_all("SELECT 1 FROM waste_log") == []


async def test_a_test_session_pantry_shows_flagged_hedges_and_no_garbled_names(isolated_data: Path) -> None:
    rows = {str(r["name"]): r for r in await _session_rows()}
    flagged = {n for n, r in rows.items() if r["vision_uncertain"]}

    # a real hedge keeps vision's own wording and gains the flag the page's "Vision wrote" marker needs
    hedges = (
        "meat likely pork",
        "baguette or bread roll",
        "green onion or leek",
        "yogurt or cream",
        "yogurt or dairy product champlain",
    )
    for hedge in hedges:
        assert rows[hedge]["vision_uncertain"] == 1 and rows[hedge]["vision_text"] == hedge
    # the model's own don't-know output is made coherent; what vision wrote is kept as vision_text
    assert rows["unidentified meat"]["vision_text"] == "meat unspecified type"
    assert rows["unidentified nut"]["vision_text"] == "nut unspecified type"
    # names the fixture stores damaged by the OLD normalizer are put back the way vision wrote them
    assert rows["meat looks like ham or pork"]["vision_text"] == "Meat looks like ham or pork"
    assert rows["meat looks like pork or beef"]["vision_text"] == "Meat looks like pork or beef"
    assert rows["cream or demi creme"]["vision_text"] == "Cream or demi-crème"
    assert {"unidentified meat", "unidentified nut", "meat looks like ham or pork"} <= flagged
    assert all(rows[n]["vision_text"] for n in flagged)  # every flagged row can show its marker
    garbled = ("look like", "cr me", "ecr me", "unspecified", "strawberry in")
    assert [n for n in rows if any(g in n for g in garbled)] == []
    assert "strawberry" in rows  # the fixture's "strawberry in" now loads as the ingredient it names
    assert (
        "cream demi ecr me" not in rows and rows["cream demi ecreme"]["vision_text"] == "Cream, demi-écrémé"
    )


async def test_the_evaluation_reset_keeps_the_raw_vision_output_and_the_fixture_file_is_untouched(
    isolated_data: Path,
) -> None:
    from mealsight.seed.demo_pantry import load_demo_pantry

    raw = settings.demo_pantry_fixture_path.read_text()
    for name in (
        "meat look like ham or pork",
        "meat likely pork",
        "cream demi ecr me",
        "yogurt or dairy product champlain",
    ):
        assert name in raw  # the fixture keeps vision's words verbatim

    await load_demo_pantry(with_amounts=False)  # the evaluation reset
    names = {str(r["name"]) for r in await get_pantry_db().fetch_all("SELECT name FROM pantry")}
    assert "meat look like ham or pork" in names and "cream demi ecr me" in names
    assert not any(
        r["vision_uncertain"] for r in await get_pantry_db().fetch_all("SELECT vision_uncertain FROM pantry")
    )


async def test_under_a_pinned_clock_the_days_left_do_not_depend_on_when_the_run_starts(
    isolated_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wall-clock dependence the pinned clock exists to remove, in its second place: the pantry. The rows
    are stamped at the pinned moment and freshness is counted from the pinned date, so a run started a week
    after the reset sees the same days left as one started a minute after it."""
    from datetime import date

    from mealsight.seed.demo_pantry import load_demo_pantry
    from mealsight.utils.pinned_clock import NOW_OVERRIDE_ENV

    monkeypatch.setenv(NOW_OVERRIDE_ENV, "2026-12-26T16:00:00")
    await load_demo_pantry(with_amounts=False)
    stamps = await get_pantry_db().fetch_one(
        "SELECT MIN(date(added_date)) lo, MAX(date(added_date)) hi FROM pantry"
    )
    assert stamps is not None and (stamps["lo"], stamps["hi"]) == ("2026-12-26", "2026-12-26")
    pantry = await get_pantry(pantry_db=get_pantry_db())
    days = {i.name: i.days_remaining for i in pantry}
    assert all(i.days_remaining is None or i.days_remaining >= i.estimated_shelf_days for i in pantry)
    # the same answer counted by the real calendar would be a week or more off (it is not 2026-12-26 now)
    real = await get_pantry(pantry_db=get_pantry_db(), today=date(2027, 1, 2))
    assert {i.name: i.days_remaining for i in real} != days


def test_an_explicit_moment_ignores_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, date, datetime

    from mealsight.pantry.expiry import UTC_ZONE, today_in
    from mealsight.utils.pinned_clock import NOW_OVERRIDE_ENV

    monkeypatch.setenv(NOW_OVERRIDE_ENV, "2026-12-26T16:00:00")
    assert today_in(UTC_ZONE) == date(2026, 12, 26)
    assert today_in(UTC_ZONE, datetime(2027, 3, 1, 12, tzinfo=UTC)) == date(2027, 3, 1)
    monkeypatch.setenv(NOW_OVERRIDE_ENV, "not a time")  # a malformed pin falls back to the real clock
    assert today_in(UTC_ZONE) == datetime.now(UTC).date()
