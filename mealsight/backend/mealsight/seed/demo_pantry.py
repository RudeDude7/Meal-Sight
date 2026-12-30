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


async def _apply_amounts(pantry_db: Database, amounts_path: Path, synonyms: dict[str, str]) -> int:
    """Gives the listed items a real container amount (see demo_pantry_amounts.json). Returns how many.

    Every listed item must be a single container already in the pantry (quantity 1), so the row's quantity,
    which the evaluation baseline hashes, stays what the fixture says: quantity = ceil(remaining / size) = 1.
    """
    if not amounts_path.exists():
        return 0
    count = 0
    for name, spec in json.loads(amounts_path.read_text())["items"].items():
        canonical = resolve_canonical(normalize_ingredient(name), synonyms)
        size, remaining = float(spec["size"]), float(spec["remaining"])
        row = await pantry_db.fetch_one("SELECT id, quantity FROM pantry WHERE name = ?", (canonical,))
        if row is None or row["quantity"] != 1 or not 0 < remaining <= size:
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


async def load_demo_pantry(
    pantry_db: Database | None = None,
    recipe_db: Database | None = None,
    fixture_path: Path | None = None,
    with_amounts: bool = True,
) -> int:
    """Replaces the pantry table with the fixture, stamped now. Returns the number of rows added.

    with_amounts also gives a few items a real container amount, from demo_pantry_amounts.json beside the
    fixture (nothing happens when that file is absent). The evaluation reset turns it off, so a scored run
    sees the pantry its baseline was measured on.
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
    if with_amounts:
        amounts = (fixture_path or settings.demo_pantry_fixture_path).with_name(AMOUNTS_NAME)
        await _apply_amounts(pantry_db, amounts, synonyms)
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
