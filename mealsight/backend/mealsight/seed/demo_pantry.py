"""The demo pantry: loading it from the committed fixture, and refreshing it when a container starts.

WHY AT STARTUP, NOT AT BUILD. Pantry expiry is computed from each row's added_date. Loading the fixture at
image build time stamped every row with the BUILD date, so a deployed demo aged from the last deploy: two
days after a deploy the fixture's chicken (2-day shelf life) was already waste, and after a month most of the
pantry was. Loading it when the container starts stamps the rows with the start time, so every spin-up begins
with a pantry whose days_remaining equals the shelf-life estimate. The fixture holds no dates at all
(only names, quantities, units, categories), so nothing is baked in.

COLD START VS RESTART. On an ephemeral filesystem a new container always starts from the image, whose
pantry is empty (the build no longer loads it), so a cold start is simply "no marker file": reset. The
marker, written after each reset next to the databases, matters only when the SAME container starts again
with its filesystem intact (a local `docker restart`, a crash-restart policy). Inside
demo_reset_keep_hours the pantry, and anything a visitor added to it, is kept. Past that window it is
refreshed, because the fixture's short-lived items would by then have aged anyway. On Render's free tier a
spin-down discards the container, so every wake-up is a cold start and the marker never matters.

Only the pantry table is touched. Grocery lists, the consumption and waste logs and the user database are
left alone (a new container has none of them populated either).
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from mealsight.config.settings import settings
from mealsight.db import close_all, get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.db.init import init_all_databases
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import IncoherentAmounts, amounts_problems, settle_amounts
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.update import update_pantry
from mealsight.seed.load_shelf_life import load_shelf_life
from mealsight.utils.logging import get_logger
from mealsight.utils.pinned_clock import pinned_now

logger = get_logger("mealsight.seed.demo_pantry")

MARKER_NAME = ".demo_pantry_reset"

ResetOutcome = Literal["reset", "kept", "failed"]


def merged_fixture_items(fixture: dict[str, Any], synonyms: dict[str, str]) -> dict[str, PantryItemInput]:
    """The fixture's items, one per canonical name. An item seen in several photos is one fridge photographed
    from several angles, so it collapses to a single entry (the largest quantity) rather than summing."""
    merged: dict[str, PantryItemInput] = {}
    # Photo items first, then the two hand-added parts; a repeated name keeps the largest quantity.
    for items in [*fixture["photos"].values(), fixture["staples"], fixture.get("kitchen_basics", [])]:
        for raw in items:
            item = PantryItemInput(**raw)
            key = resolve_canonical(normalize_ingredient(item.name), synonyms)
            kept = merged.get(key)
            if kept is None or (item.quantity or 0.0) > (kept.quantity or 0.0):
                merged[key] = item
    return merged


AMOUNTS_NAME = "demo_pantry_amounts.json"
SESSION_NAME = "demo_pantry_session.json"


async def _apply_amounts(pantry_db: Database, amounts_path: Path, synonyms: dict[str, str]) -> int:
    """Gives the listed items a real container amount (see demo_pantry_amounts.json). Returns how many.

    The row's container count, which the evaluation baseline hashes, stays what the fixture says: a listed
    item must already be in the pantry with a count, `remaining` can be up to size x that count, and a line
    whose amounts the container rule would turn into a different count is skipped.
    """
    if not amounts_path.exists():
        return 0
    count = 0
    for name, spec in json.loads(amounts_path.read_text())["items"].items():
        canonical = resolve_canonical(normalize_ingredient(name), synonyms)
        size, remaining = float(spec["size"]), float(spec["remaining"])
        row = await pantry_db.fetch_one("SELECT id, quantity FROM pantry WHERE name = ?", (canonical,))
        if row is None or not row["quantity"] or not 0 < remaining <= size * row["quantity"]:
            logger.warning("demo_amount_skipped", name=name)
            continue
        # The one rule decides what the row holds (the count follows from what is left); a fixture line it
        # would not store is skipped like any other that does not fit, and one that would change the count
        # the baseline hashes is skipped too.
        try:
            settled = settle_amounts(
                quantity=row["quantity"],
                package_amount=size,
                package_unit=spec["unit"],
                remaining_amount=remaining,
            )
        except IncoherentAmounts as exc:
            logger.warning("demo_amount_skipped", name=name, reason=str(exc))
            continue
        if settled.quantity != row["quantity"]:
            logger.warning("demo_amount_skipped", name=name, reason="would change the container count")
            continue
        await pantry_db.execute(
            "UPDATE pantry SET quantity = ?, package_amount = ?, package_unit = ?, remaining_amount = ?, "
            "sizes_differ = ? WHERE id = ?",
            (
                settled.quantity,
                settled.package_amount,
                settled.package_unit,
                settled.remaining_amount,
                settled.sizes_differ,
                row["id"],
            ),
        )
        count += 1
    return count


async def apply_session_extras(
    pantry_db: Database, session_path: Path, synonyms: dict[str, str], now: datetime | None = None
) -> dict[str, int]:
    """What a TEST SESSION adds on top of the sized demo pantry: rows with different freshness (a printed date
    a day or two away, one already past, some that only age), one not seen for weeks, rows whose quantity is
    deliberately unknown, and one row built from containers of two sizes. It does NOT do anything a tester is
    there to do: no grocery list, no stocked or part-bought line, no plan. Every amount goes through the
    container rule and every printed date through the same edit the Pantry page uses. Returns what it did.
    A name that is not in the pantry is skipped, loudly."""
    from mealsight.pantry.amounts import settle_amounts
    from mealsight.pantry.edit import PantryEditError, edit_pantry_item

    # The tester's own clock, not UTC: a printed date "tomorrow" is tomorrow where the page is read (the
    # page counts days in the browser's zone), and a UTC "today" is not yet today for someone behind it.
    now = now or datetime.now().astimezone()
    spec = json.loads(session_path.read_text())
    done = {
        "printed_dates": 0,
        "aged": 0,
        "unseen": 0,
        "unknown": 0,
        "mixed_sizes": 0,
        "vision_flagged": 0,
        "vision_rewritten": 0,
    }

    async def row_id(name: str) -> int | None:
        canonical = resolve_canonical(normalize_ingredient(name), synonyms)
        row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = ?", (canonical,))
        if row is None:
            logger.warning("session_row_missing", name=name)
            return None
        return int(row["id"])

    vision = spec.get("vision_names", {})
    for name in vision.get("keep_and_flag", []):
        # A real hedge: vision's own wording stays, and the row says vision was unsure (the page shows it).
        if (item_id := await row_id(name)) is not None:
            await pantry_db.execute(
                "UPDATE pantry SET vision_text = ?, vision_uncertain = 1 WHERE id = ?", (name, item_id)
            )
            done["vision_flagged"] += 1
    for name, change in {**vision.get("repair_fixture", {}), **vision.get("rewrite", {})}.items():
        # Garbled or truncated output, made coherent through the Pantry page's own rename (which merges into
        # a row that already has that name); what vision wrote is kept as vision_text on a row that survives.
        if (item_id := await row_id(name)) is not None:
            try:
                renamed = await edit_pantry_item(
                    item_id,
                    {"name": change["to"]},
                    pantry_db=pantry_db,
                    synonym_map=synonyms,
                    today=now.date(),
                )
            except PantryEditError as exc:  # a rename that cannot be made is skipped, never a failed reset
                logger.warning("session_rename_skipped", name=name, to=change["to"], reason=exc.message)
                continue
            if renamed.merged_into_id is None:
                await pantry_db.execute(
                    "UPDATE pantry SET vision_text = ?, vision_uncertain = ? WHERE id = ?",
                    (change.get("vision_text", name), 1 if change.get("flag") else 0, item_id),
                )
            done["vision_rewritten"] += 1
    for name, days in spec.get("printed_expiry_days", {}).items():
        if (item_id := await row_id(name)) is not None:
            due = (now + timedelta(days=int(days))).date().isoformat()
            await edit_pantry_item(
                item_id, {"expiry_date": due}, pantry_db=pantry_db, synonym_map=synonyms, today=now.date()
            )
            done["printed_dates"] += 1
    stamp = "%Y-%m-%d %H:%M:%S"
    for name, days in spec.get("added_days_ago", {}).items():
        if (item_id := await row_id(name)) is not None:
            when = (now - timedelta(days=int(days))).astimezone(UTC).strftime(stamp)
            await pantry_db.execute(
                "UPDATE pantry SET added_date = ?, last_seen_date = ? WHERE id = ?", (when, when, item_id)
            )
            done["aged"] += 1
    for name, days in spec.get("last_seen_days_ago", {}).items():
        if (item_id := await row_id(name)) is not None:
            await pantry_db.execute(
                "UPDATE pantry SET last_seen_date = ? WHERE id = ?",
                ((now - timedelta(days=int(days))).astimezone(UTC).strftime(stamp), item_id),
            )
            done["unseen"] += 1
    for name in spec.get("unknown_quantity", []):
        if (item_id := await row_id(name)) is not None:
            await pantry_db.execute(
                "UPDATE pantry SET quantity = NULL, package_amount = NULL, package_unit = NULL, "
                "remaining_amount = NULL, sizes_differ = NULL WHERE id = ?",
                (item_id,),
            )
            done["unknown"] += 1
    for name, mixed in spec.get("mixed_sizes", {}).items():
        if (item_id := await row_id(name)) is not None:
            sizes = [float(s) for s in mixed["sizes"]]
            average = sum(sizes) / len(sizes)  # what the row stores when two sizes are added to it
            settled = settle_amounts(
                quantity=None,
                package_amount=average,
                package_unit=mixed["unit"],
                remaining_amount=float(mixed["remaining"]),
                sizes_differ=True,
            )
            await pantry_db.execute(
                "UPDATE pantry SET quantity = ?, package_amount = ?, package_unit = ?, remaining_amount = ?, "
                "sizes_differ = ? WHERE id = ?",
                (
                    settled.quantity,
                    settled.package_amount,
                    settled.package_unit,
                    settled.remaining_amount,
                    settled.sizes_differ,
                    item_id,
                ),
            )
            done["mixed_sizes"] += 1
    return done


async def load_demo_pantry(
    pantry_db: Database | None = None,
    recipe_db: Database | None = None,
    fixture_path: Path | None = None,
    with_amounts: bool = True,
    session: bool = False,
) -> int:
    """Replaces the pantry table with the fixture, stamped now (or at the pinned moment when MEALSIGHT_NOW is
    set). Returns the number of rows added.

    with_amounts also gives a few items a real container amount, from demo_pantry_amounts.json beside the
    fixture (nothing happens when that file is absent). The evaluation reset turns it off, so a scored run
    sees the pantry its baseline was measured on. session=True is a TEST SESSION: the sized pantry plus
    apply_session_extras (varied freshness, an unknown quantity, mixed container sizes); it implies
    with_amounts and is only for scripts/prepare_test_session.py.
    """
    pantry_db = pantry_db or get_pantry_db()
    recipe_db = recipe_db or get_recipe_db()
    # A fresh container (or checkout) has the recipe database from the build but may not yet have the pantry
    # tables or the shelf-life reference that sets each row's estimated_shelf_days. Both calls are idempotent.
    await init_all_databases()
    await load_shelf_life(pantry_db)
    fixture = json.loads((fixture_path or settings.demo_pantry_fixture_path).read_text())
    synonyms = await load_synonym_map(recipe_db)
    merged = merged_fixture_items(fixture, synonyms)

    await pantry_db.execute("DELETE FROM pantry")
    await pantry_db.execute("DELETE FROM sqlite_sequence WHERE name = 'pantry'")
    await pantry_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    result = await update_pantry(list(merged.values()), pantry_db=pantry_db, synonym_map=synonyms)
    if (pinned := pinned_now()) is not None:
        # Under a pinned clock (the evaluation's) the rows are stamped at the pinned moment, not at the real
        # time, so the days each item has left are the same whenever the run starts.
        stamp = pinned.strftime("%Y-%m-%d %H:%M:%S")
        await pantry_db.execute("UPDATE pantry SET added_date = ?, last_seen_date = ?", (stamp, stamp))
    if with_amounts or session:
        amounts = (fixture_path or settings.demo_pantry_fixture_path).with_name(AMOUNTS_NAME)
        await _apply_amounts(pantry_db, amounts, synonyms)
    if session:
        extras = (fixture_path or settings.demo_pantry_fixture_path).with_name(SESSION_NAME)
        if extras.exists():
            await apply_session_extras(pantry_db, extras, synonyms)
    await pantry_db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    await _require_rule(pantry_db)
    return result.added_count


async def _require_rule(pantry_db: Database) -> None:
    """A demo pantry that breaks the container rule (or holds one name twice) is a bug in the loader or the
    fixture: say so now, with the rows, rather than seed a pantry the rest of the app believes impossible."""
    rows = [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry")]
    problems = [f"{row['name']}: {text}" for row in rows for text in amounts_problems(row)]
    names = [row["name"] for row in rows]
    problems += [f"{name}: held more than once" for name in sorted({n for n in names if names.count(n) > 1})]
    if problems:
        raise RuntimeError("The demo pantry breaks the container rule:\n  " + "\n  ".join(problems))


def _marker_path() -> Path:
    return Path(settings.pantry_db_path).parent / MARKER_NAME


def _marker_age_hours(path: Path) -> float | None:
    try:
        return (time.time() - path.stat().st_mtime) / 3600.0
    except OSError:
        return None


async def refresh_demo_pantry_on_startup() -> ResetOutcome:
    """Called once when the API starts, when settings.demo_reset_on_startup is on. Never raises: a failed
    reset is logged and the app starts with whatever pantry it has."""
    marker = _marker_path()
    age = _marker_age_hours(marker)
    if age is not None and age < settings.demo_reset_keep_hours:
        logger.info("demo_pantry_kept", marker_age_hours=round(age, 2))
        return "kept"
    try:
        added = await load_demo_pantry()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(time.time()))
    except Exception:
        logger.error("demo_pantry_reset_failed", exc_info=True)
        return "failed"
    finally:
        await close_all()  # this process does not otherwise hold database connections; the MCP servers do
    logger.info("demo_pantry_reset", rows=added)
    return "reset"
