"""update_pantry — merges a batch of reported items (typically from
vision analysis) into the pantry table.

Deterministic, no LLM calls. Every item name is resolved through the
exact same normalizer and synonym table the ingredient matcher uses
(mealsight.matching), so "scallions" and "green onion" — or "Chopped
tomatoes" and "tomato" — merge into the same pantry row rather than
becoming two.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime

from mealsight.config.settings import settings
from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import fold_accents, normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.deduction import is_indivisible
from mealsight.pantry.limits import total_problem
from mealsight.pantry.models import FlaggedPantryItem, PantryChangeDetail, PantryItemInput, PantryUpdateResult
from mealsight.pantry.quantity_display import quantity_label
from mealsight.pantry.shelf_life import load_shelf_life_map, resolve_shelf_life
from mealsight.utils.logging import get_logger
from mealsight.utils.names import clean_name

logger = get_logger(__name__)


def _is_clean_fresh(status: str) -> bool:
    return status.strip().lower() == "fresh"


def _record_contradicted_by_sighting(
    row_age_days: int, shelf_days: int | None, item: PantryItemInput
) -> bool:
    """True when the row says the item is at or past its shelf life but
    the photo explicitly observed it as fresh. Only then is there
    evidence the stored added_date no longer describes what is on the
    shelf (a replacement was bought, or the estimate was too short)."""
    return (
        item.freshness_observed
        and _is_clean_fresh(item.freshness_status)
        and shelf_days is not None
        and row_age_days >= shelf_days
    )


async def _find_stale_items(pantry_db: Database) -> list[FlaggedPantryItem]:
    """Scans every current pantry row (not just this batch — a stale
    item is by definition one that wasn't just re-confirmed) and flags
    any whose last_seen_date is older than settings.stale_pantry_item_days."""
    rows = await pantry_db.fetch_all("SELECT id, name, last_seen_date FROM pantry")
    now = datetime.utcnow()

    flagged: list[FlaggedPantryItem] = []
    for row in rows:
        last_seen = parse_sqlite_timestamp(row["last_seen_date"])
        days_since_seen = (now - last_seen).days
        if days_since_seen > settings.stale_pantry_item_days:
            flagged.append(
                FlaggedPantryItem(
                    id=row["id"], name=row["name"], last_seen_date=last_seen, days_since_seen=days_since_seen
                )
            )
    return flagged


async def update_pantry(
    items: Sequence[PantryItemInput],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> PantryUpdateResult:
    """Merges items into the pantry table.

    An item whose canonical name matches an existing row has its
    quantity ADDED to what's already there and last_seen_date refreshed;
    added_date (which expiry is computed from) is kept, since a sighting
    proves existence, not age. The one exception: if the row is already
    at or past its shelf life and the photo explicitly observed the item
    as fresh, the stored date is contradicted by current evidence, so
    added_date restarts and the quantity is replaced by the new sighting.
    An unobserved freshness (the "fresh" column default) never counts. An item with no
    match is inserted fresh, with estimated_shelf_days assigned by
    mealsight.pantry.shelf_life.resolve_shelf_life. Existing pantry rows
    absent from this batch are left completely untouched — never
    deleted — since a real pantry has cabinets and drawers no single
    photo sees.

    synonym_map defaults to loading from the real recipes.db (where
    ingredient_synonyms actually lives — it's a recipes.db table, not a
    pantry.db one) if not supplied; pass one directly to test against a
    hand-built map without a second real database.
    """
    pantry_db = pantry_db or get_pantry_db()
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())
    shelf_life_map = await load_shelf_life_map(pantry_db)

    details: list[PantryChangeDetail] = []
    added_count = 0
    updated_count = 0

    pending = list(items)
    retried: set[int] = set()  # indexes (in `items`) already re-run after losing an insert race
    order = {id(item): index for index, item in enumerate(items)}
    while pending:
        item = pending.pop(0)
        original = item
        canonical = resolve_canonical(normalize_ingredient(item.name), synonym_map)
        if not canonical:
            # A name of only packaging words ("fresh", "canned") names no food: never store a nameless row.
            logger.warning("pantry_item_without_ingredient_skipped", name=item.name)
            continue
        typed = clean_name(item.name)
        # A count of nothing or less is not a count ("I see it, I cannot say how many"): it is stored as
        # unknown, never as 0 (the database refuses a quantity that is not above 0).
        if item.quantity is not None and not (math.isfinite(item.quantity) and item.quantity > 0):
            logger.info("sighting_count_not_positive_stored_unknown", name=canonical, was=item.quantity)
            item = item.model_copy(update={"quantity": None})
        # A photo cannot see half an egg. A count that is a fraction of something used whole (the cook never
        # splits it) is rounded to the nearest whole one, and says so; the sighting itself is kept.
        rounded_from: float | None = None
        if (
            item.quantity is not None
            and abs(item.quantity - round(item.quantity)) > 1e-9
            and is_indivisible(canonical, item.name, item.unit)
        ):
            rounded_from = item.quantity
            item = item.model_copy(update={"quantity": float(max(1, math.floor(item.quantity + 0.5)))})
            logger.info("sighting_count_rounded", name=canonical, was=rounded_from, now=item.quantity)
        existing = await pantry_db.fetch_one(
            "SELECT id, quantity, unit, estimated_shelf_days, added_date, freshness_status, expiry_source, "
            "package_amount "
            "FROM pantry WHERE name = ?",
            (canonical,),
        )

        if existing is not None:
            added = parse_sqlite_timestamp(existing["added_date"])
            age_days = (datetime.utcnow().date() - added.date()).days
            # A photo seeing the item "fresh" can contradict a GUESSED shelf life; it cannot contradict a
            # date the user read off the pack, so a printed or derived expiry is never restarted by one.
            tracked = existing["package_amount"] is not None
            if tracked:
                # A packaged item with a stated amount: a photo cannot see grams, and adding a count would
                # break "containers = ceil(remaining / size)". The sighting only refreshes last_seen (and
                # freshness when observed); the amount stays what the user and cooking made it.
                new_quantity = existing["quantity"]
                rounded_from = None  # the count is not used for a tracked row, so nothing was rounded into it
                status = item.freshness_status if item.freshness_observed else existing["freshness_status"]
                await pantry_db.execute(
                    "UPDATE pantry SET freshness_status = ?, last_seen_date = CURRENT_TIMESTAMP WHERE id = ?",
                    (status, existing["id"]),
                )
            elif existing["expiry_source"] == "estimated" and _record_contradicted_by_sighting(
                age_days, existing["estimated_shelf_days"], item
            ):
                # The stored batch is past its shelf life and this photo
                # shows the item fresh: the row now describes the new
                # sighting, so the clock restarts and the old (presumed
                # spoiled) quantity is replaced, not added to.
                new_quantity = item.quantity if item.quantity is not None else existing["quantity"]
                await pantry_db.execute(
                    "UPDATE pantry SET quantity = ?, freshness_status = ?, "
                    "added_date = CURRENT_TIMESTAMP, last_seen_date = CURRENT_TIMESTAMP WHERE id = ?",
                    (new_quantity, item.freshness_status, existing["id"]),
                )
            else:
                # added_date is deliberately untouched: a sighting proves
                # the item exists, not how old it is. freshness_status is
                # only overwritten by an actual observation.
                # Unknown plus unknown is unknown: "leave it blank if you don't know" has to survive adding.
                # (An unknown amount plus a known one is the known one: that much is sure.)
                new_quantity = (
                    None
                    if existing["quantity"] is None and item.quantity is None
                    else (existing["quantity"] or 0.0) + (item.quantity or 0.0)
                )
                if total_problem(existing["quantity"], item.quantity):
                    # Never write a sum a row cannot hold (it would read back as null or infinity). The typed
                    # path refuses before it gets here; a photo count cannot reach this, so keep what was
                    # there.
                    logger.warning(
                        "pantry_quantity_sum_refused", name=canonical, existing=existing["quantity"]
                    )
                    new_quantity = existing["quantity"]
                status = item.freshness_status if item.freshness_observed else existing["freshness_status"]
                await pantry_db.execute(
                    "UPDATE pantry SET quantity = ?, freshness_status = ?, "
                    "last_seen_date = CURRENT_TIMESTAMP WHERE id = ?",
                    (new_quantity, status, existing["id"]),
                )
            if item.vision_text:
                await pantry_db.execute(
                    "UPDATE pantry SET vision_text = ?, vision_confidence = ?, vision_uncertain = ? "
                    "WHERE id = ? AND vision_text IS NULL",
                    (item.vision_text, item.vision_confidence, int(item.vision_uncertain), existing["id"]),
                )
            updated_count += 1
            details.append(
                PantryChangeDetail(
                    name=item.name,
                    canonical_name=canonical,
                    action="updated",
                    quantity_after=new_quantity,
                    quantity_before=existing["quantity"],
                    unit=existing["unit"],
                    quantity_text=quantity_label(new_quantity, existing["unit"]),
                    quantity_before_text=quantity_label(existing["quantity"], existing["unit"]),
                    rounded_from=rounded_from,
                )
            )
        else:
            shelf_days = resolve_shelf_life(canonical, item.category, shelf_life_map)
            shown = typed if typed != canonical else None
            if shown is None and item.vision_text:
                # A photo item arrives with its name already reduced to the key; the model's own
                # wording keeps the accent ("demi-crème"). Show that when it is the same ingredient.
                said = clean_name(item.vision_text)
                if fold_accents(said) != said and normalize_ingredient(said) == canonical:
                    shown = said
            try:
                await pantry_db.execute(
                    """
                    INSERT INTO pantry (
                        name, quantity, unit, category, freshness_status,
                        estimated_shelf_days, added_date, last_seen_date, source,
                        vision_text, vision_confidence, vision_uncertain, display_name
                    ) VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'photo', ?, ?, ?, ?)
                    """,
                    (
                        canonical,
                        item.quantity,
                        item.unit,
                        item.category,
                        item.freshness_status,
                        shelf_days,
                        item.vision_text,
                        item.vision_confidence,
                        int(item.vision_uncertain),
                        # The name as typed, shown back as typed. The match key above is untouched.
                        shown,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                # The name is unique in the database. Another request inserted this item between our look
                # and our insert: it is a sighting of a row that exists now, so run it again as one (once).
                if "UNIQUE" not in str(exc) or order[id(original)] in retried:  # a rule trigger is not a race
                    raise
                retried.add(order[id(original)])
                logger.info("pantry_insert_lost_race_retried_as_merge", name=canonical)
                pending.insert(0, original)
                continue
            added_count += 1
            details.append(
                PantryChangeDetail(
                    name=item.name,
                    canonical_name=canonical,
                    action="added",
                    quantity_after=item.quantity,
                    unit=item.unit,
                    quantity_text=quantity_label(item.quantity, item.unit),
                    rounded_from=rounded_from,
                )
            )

    flagged_items = await _find_stale_items(pantry_db)

    return PantryUpdateResult(
        added_count=added_count,
        updated_count=updated_count,
        flagged_count=len(flagged_items),
        details=details,
        flagged_items=flagged_items,
    )
