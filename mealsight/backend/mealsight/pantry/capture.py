"""Grocery capture: propose items from what vision saw, then write only what the user confirmed.

The Home page reads a photo and merges what vision found straight into the pantry, because it serves
"what can I cook right now" and speed matters. Vision is wrong about half the time on this corpus,
so this is the second, deliberate path, for "I just got back from the shop": vision PROPOSES
(nothing is written), the user corrects and confirms, and only then is anything written. Both paths
read the photo with the same perception code (mealsight.perception.processor.analyze_fridge_photo)
and write through the same merge (update_pantry); this module holds only what is genuinely separate:
turning a perception into editable proposals, and applying confirmed items.

Confirmed items are a statement about what was just BOUGHT, so by default a confirmed quantity is
ADDED to what is already in the pantry. Each item can instead be marked "replace" (set the quantity
to exactly this), which is the right choice when the user is correcting a count rather than adding
stock. Neither is ever silent: the proposal says what is already there.

Deterministic, no LLM calls here (the vision call happens before this module is used).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.aliases import record_correction
from mealsight.pantry.amounts import settle_amounts, snap_amount, to_package_amount
from mealsight.pantry.category import PANTRY_CATEGORIES, resolve_category
from mealsight.pantry.deduction import whole_only_problem
from mealsight.pantry.edit import PantryEditError, edit_pantry_item, validate_expiry_changes
from mealsight.pantry.expiry import ExpiryInputError, resolve_timezone, today_in
from mealsight.pantry.limits import package_size_problem, quantity_problem, total_problem
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.shelf_life import load_shelf_life_map, resolve_shelf_life
from mealsight.pantry.unit_compat import units_comparable
from mealsight.pantry.update import update_pantry
from mealsight.utils.logging import get_logger
from mealsight.utils.names import clean_name
from mealsight.utils.vision_uncertainty import analyse_vision_name

logger = get_logger("mealsight.pantry.capture")

# A photo that yields this many items is a cluttered shelf, which vision reads far less accurately
# than one clear item; the UI says so (once) and the proposals are still all shown.
CROWDED_ITEM_COUNT = 8
# A hard ceiling on one confirmation, so a request cannot ask for thousands of writes.
MAX_CONFIRM_ITEMS = 100
MAX_NAME_LENGTH = 80
MAX_UNIT_LENGTH = 24
# A category of "auto" means "work it out from the name" (the same rules a photo's items go through).
AUTO_CATEGORY = "auto"


@dataclass(frozen=True)
class DetectedItem:
    """One thing vision reported, as plain data (the perception package's own types are not imported here)."""

    name: str
    quantity: float | None
    unit: str | None
    category: str
    freshness: str | None = None
    confidence: str | None = None
    vision_text: str | None = None
    uncertain: bool = False
    corrected_from: str | None = None


class ExistingStock(BaseModel):
    """What the pantry already holds under the same (canonical) name."""

    model_config = ConfigDict(frozen=True)

    id: int
    quantity: float | None
    unit: str | None
    added_date: str
    # The size of one container the row is tracked in (g or ml): more of it can start from the same size.
    package_amount: float | None = None
    package_unit: str | None = None


class ProposedItem(BaseModel):
    """One editable form's worth of pre-filled fields. Anything vision did not report is None, not a guess;
    the shelf-life estimate is offered as an estimate (estimated_expiry_date), never written as a
    printed date.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    category: str
    freshness: str | None
    confidence: str | None
    estimated_shelf_days: int
    estimated_expiry_date: date
    existing: ExistingStock | None
    # Vision's own words, shown when vision hedged or when a remembered correction changed the name.
    vision_text: str | None = None
    uncertain: bool = False
    corrected_from: str | None = None


class ScanProposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ProposedItem]
    identified_count: int
    crowded: bool
    as_of_date: date
    timezone: str


class ConfirmItem(BaseModel):
    """One reviewed item. mode "add" adds `quantity` to what is already in the pantry; "replace" sets it."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None = None
    unit: str | None = None
    category: str = "other"
    mode: Literal["add", "replace"] = "add"
    expiry_date: str | None = None
    manufactured_date: str | None = None
    duration_value: int | None = None
    duration_unit: str | None = None
    # What vision wrote for this item (kept on the row); a rename of a hedged phrase is remembered.
    vision_text: str | None = None
    vision_confidence: str | None = None
    # The amount in ONE container, from the label ("450" "g"). Any weight or volume unit; stored as g or ml.
    # With it, `quantity` is how many containers (1 when left blank).
    package_amount: float | None = None
    package_amount_unit: str | None = None
    # Only when stocking from the grocery list: which LINE this purchase answers, when the pantry name
    # differs (a line "yeast" bought as "dried yeast sachets"). Never written to the pantry. The line keeps
    # what the recipe needs; what was bought is this item.
    grocery_line: str | None = None

    @field_validator("unit", "package_amount_unit", "grocery_line", mode="before")
    @classmethod
    def _clean_typed_text(cls, value: object) -> object:
        # The same cleaning as a name; a field left with nothing in it is simply not given.
        return (clean_name(value) or None) if isinstance(value, str) else value

    @field_validator("name", mode="before")
    @classmethod
    def _clean_typed_name(cls, value: object) -> object:
        # Control characters (a null byte) are never part of a name: stripped here, so what is echoed back,
        # stored and shown is already clean. Everything else is kept exactly as typed.
        return clean_name(value) if isinstance(value, str) else value


class ConfirmOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    stored_name: str | None
    status: Literal["added", "increased", "replaced", "failed"]
    quantity_after: float | None = None
    error: str | None = None


class ConfirmResult(BaseModel):
    """Per-item outcomes, so a partial failure is reported item by item and never hidden."""

    model_config = ConfigDict(frozen=True)

    outcomes: list[ConfirmOutcome]
    added_count: int
    increased_count: int
    replaced_count: int
    failed_count: int


def _merge_duplicates(items: Sequence[DetectedItem]) -> list[DetectedItem]:
    """Vision sometimes lists one ingredient twice under spellings that canonicalise to the same name
    ("tomato", "tomatoes"). One form per ingredient: quantities add when both are known and the
    units agree; otherwise the first reading is kept and nothing is invented.
    """
    merged: dict[str, DetectedItem] = {}
    for item in items:
        kept = merged.get(item.name)
        if kept is None:
            merged[item.name] = item
        elif (
            kept.quantity is not None and item.quantity is not None and (kept.unit or "") == (item.unit or "")
        ):
            merged[item.name] = DetectedItem(
                kept.name,
                kept.quantity + item.quantity,
                kept.unit,
                kept.category,
                kept.freshness,
                kept.confidence,
                kept.vision_text,
                kept.uncertain,
                kept.corrected_from,
            )
    return list(merged.values())


async def propose_items(
    detected: Sequence[DetectedItem],
    *,
    pantry_db: Database | None = None,
    timezone: str | None = None,
    today: date | None = None,
) -> ScanProposal:
    """Editable proposals for what vision found. Writes nothing.

    Each carries what vision reported (null stays null), the category and shelf-life estimate from the
        reference table (offered as an estimate), and what the pantry already holds under that name, so
        the user sees exactly what confirming would add to.
    """
    pantry_db = pantry_db or get_pantry_db()
    tz = resolve_timezone(timezone)
    today = today or today_in(tz)
    shelf_life_map = await load_shelf_life_map(pantry_db)
    proposals: list[ProposedItem] = []
    for item in _merge_duplicates(detected):
        shelf_days = resolve_shelf_life(item.name, item.category, shelf_life_map)
        row = await pantry_db.fetch_one(
            "SELECT id, quantity, unit, added_date, package_amount, package_unit FROM pantry WHERE name = ?",
            (item.name,),
        )
        proposals.append(
            ProposedItem(
                name=item.name,
                quantity=item.quantity,
                unit=item.unit,
                category=item.category,
                freshness=item.freshness,
                confidence=item.confidence,
                vision_text=item.vision_text,
                uncertain=item.uncertain,
                corrected_from=item.corrected_from,
                estimated_shelf_days=shelf_days,
                estimated_expiry_date=today + timedelta(days=shelf_days),
                existing=(
                    ExistingStock(
                        id=int(row["id"]),
                        quantity=row["quantity"],
                        unit=row["unit"],
                        added_date=str(row["added_date"]),
                        package_amount=row["package_amount"],
                        package_unit=row["package_unit"],
                    )
                    if row is not None
                    else None
                ),
            )
        )
    return ScanProposal(
        items=proposals,
        identified_count=len(proposals),
        crowded=len(proposals) >= CROWDED_ITEM_COUNT,
        as_of_date=today,
        timezone=tz.key,
    )


def _check(item: ConfirmItem) -> tuple[str, float | None, str | None, str]:
    """The cleaned (name, quantity, unit, category) of one confirmed item, or PantryEditError naming the
    field.
    """
    name = " ".join(item.name.split())
    if not name:
        raise PantryEditError("invalid", "Every item needs a name.", "name")
    if len(name) > MAX_NAME_LENGTH:
        raise PantryEditError("invalid", f"Keep the name under {MAX_NAME_LENGTH} characters.", "name")
    quantity = item.quantity
    if quantity is not None and (not math.isfinite(quantity) or quantity <= 0):
        raise PantryEditError(
            "invalid", "Quantity must be more than 0 (leave it blank if you don't know).", "quantity"
        )
    if quantity is not None and (problem := quantity_problem(quantity)):
        raise PantryEditError("invalid", problem, "quantity")
    unit = " ".join((item.unit or "").split()) or None
    if unit is not None and len(unit) > MAX_UNIT_LENGTH:
        raise PantryEditError("invalid", f"Keep the unit under {MAX_UNIT_LENGTH} characters.", "unit")
    category = (item.category or "other").strip().lower()
    if category != AUTO_CATEGORY and category not in PANTRY_CATEGORIES:
        raise PantryEditError(
            "invalid", f"Category must be one of {', '.join(PANTRY_CATEGORIES)}.", "category"
        )
    return name, quantity, unit, category


def _package(item: ConfirmItem) -> tuple[float, str] | None:
    """The container size as (amount in g or ml, 'g' or 'ml'), None when the item has no amount."""
    if item.package_amount is None:
        return None
    if not math.isfinite(item.package_amount) or item.package_amount <= 0:
        raise PantryEditError("invalid", "The amount must be more than 0.", "package_amount")
    if problem := quantity_problem(item.package_amount, "The amount"):
        raise PantryEditError("invalid", problem, "package_amount")
    converted = to_package_amount(item.package_amount, item.package_amount_unit)
    if converted is None:
        raise PantryEditError(
            "invalid",
            "Give the amount in a weight or volume unit (g, kg, oz, lb, ml, l, cup).",
            "package_amount_unit",
        )
    if problem := quantity_problem(converted[0], "The amount"):  # after conversion: 1,000 kg is 1,000,000 g
        raise PantryEditError("invalid", problem, "package_amount")
    if problem := package_size_problem(converted[0]):
        raise PantryEditError("invalid", problem, "package_amount")
    return converted


async def _add_package(
    pantry_db: Database, existing: Any, canonical: str, containers: float, size: float, unit: str
) -> None:
    """Adds `containers` more containers of `size` to a row that already tracks an amount, or raises."""
    if existing["package_unit"] != unit:
        raise PantryEditError(
            "conflict",
            f"Your pantry holds {canonical} by {existing['package_unit']} and this is {unit}. Use the same "
            "unit, or choose Replace.",
        )
    old_containers = float(existing["quantity"] or 0.0)
    old_size = float(existing["package_amount"])
    new_containers = old_containers + containers
    # A second jar of a different size: the count follows the average size, so it stays right overall.
    differs = abs(old_size - size) >= 1e-9
    size_after = old_size if not differs else (old_size * old_containers + size * containers) / new_containers
    if problem := total_problem(existing["remaining_amount"], containers * size, "amount"):
        raise PantryEditError("conflict", problem)
    settled = settle_amounts(
        quantity=None,
        package_amount=size_after,
        package_unit=unit,
        remaining_amount=float(existing["remaining_amount"]) + containers * size,
        sizes_differ=differs or existing["sizes_differ"],
    )
    await pantry_db.execute(
        "UPDATE pantry SET quantity = ?, package_amount = ?, remaining_amount = ?, sizes_differ = ?, "
        "last_seen_date = CURRENT_TIMESTAMP WHERE id = ?",
        (
            settled.quantity,
            settled.package_amount,
            settled.remaining_amount,
            settled.sizes_differ,
            existing["id"],
        ),
    )


def _expiry_changes(item: ConfirmItem) -> dict[str, Any]:
    """The expiry edit this item asks for ({} when it asks for none): the same shapes edit_pantry_item
    takes.
    """
    if item.expiry_date:
        return {"expiry_date": item.expiry_date}
    if item.manufactured_date or item.duration_value or item.duration_unit:
        return {
            "manufactured_date": item.manufactured_date,
            "duration_value": item.duration_value,
            "duration_unit": item.duration_unit,
        }
    return {}


def _input(
    name: str, quantity: float | None, unit: str | None, category: str, item: ConfirmItem
) -> PantryItemInput:
    uncertain = bool(item.vision_text) and analyse_vision_name(item.vision_text or "").uncertain
    return PantryItemInput(
        name=name,
        quantity=quantity,
        unit=unit,
        category=category,
        vision_text=item.vision_text,
        vision_confidence=item.vision_confidence,
        vision_uncertain=uncertain,
    )


async def _confirm_one(
    item: ConfirmItem,
    pantry_db: Database,
    synonyms: Mapping[str, str],
    timezone: str | None,
    today: date,
) -> ConfirmOutcome:
    name, quantity, unit, category = _check(item)
    package = _package(item)
    if package is not None and quantity is None:
        quantity = 1.0
    if (
        package is not None
        and quantity is not None
        and (problem := quantity_problem(quantity * package[0], "The amount"))
    ):
        raise PantryEditError("invalid", problem, "quantity")  # containers times their size, in g or ml
    canonical = resolve_canonical(normalize_ingredient(name), synonyms)
    if not canonical:
        raise PantryEditError("invalid", "That name does not contain an ingredient.", "name")
    if category == AUTO_CATEGORY:
        category = resolve_category(canonical, await load_shelf_life_map(pantry_db))
    expiry = _expiry_changes(item)
    if expiry:
        validate_expiry_changes(expiry, today)  # before any write: a bad date must not leave a row behind
    held = await pantry_db.fetch_one("SELECT unit FROM pantry WHERE name = ?", (canonical,))
    if problem := whole_only_problem(
        quantity, canonical=canonical, raw_name=name, unit=unit or (held["unit"] if held else None)
    ):
        raise PantryEditError(
            "invalid", problem, "quantity"
        )  # nothing is written for a quantity the cook would never use
    # What the user settled on for something vision hedged about is remembered for the next photo.
    await record_correction(pantry_db, item.vision_text, canonical, synonyms)
    existing = await pantry_db.fetch_one("SELECT * FROM pantry WHERE name = ?", (canonical,))

    if existing is None:
        # A new ingredient goes in through the same merge the Home path uses; the estimate is assigned there.
        await update_pantry(
            [_input(name, quantity, unit, category, item)],
            pantry_db=pantry_db,
            synonym_map=synonyms,
        )
        status: Literal["added", "increased", "replaced"] = "added"
        row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = ?", (canonical,))
        row_id = int(row["id"]) if row is not None else None
        if package is not None and row_id is not None and quantity is not None:
            # "0.5 of a 200 ml bottle" is ONE container with 100 ml in it: the quantity the row was inserted
            # with is not kept, the one rule says what it holds.
            settled = settle_amounts(
                quantity=quantity,
                package_amount=package[0],
                package_unit=package[1],
                remaining_amount=quantity * package[0],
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
                    row_id,
                ),
            )
    elif item.mode == "replace":
        changes: dict[str, Any] = {"quantity": quantity, "category": category}
        if unit is not None:
            changes["unit"] = unit
        if package is not None:
            # Replace says what the row IS now: this many containers of this size, all full. (A size alone no
            # longer refills a tracked row, so the full amount is stated here.)
            assert quantity is not None
            changes.update(
                package_amount=package[0],
                package_unit=package[1],
                remaining_amount=snap_amount(quantity * package[0]),
            )
        result = await edit_pantry_item(
            int(existing["id"]),
            {**changes, **expiry},
            pantry_db=pantry_db,
            synonym_map=synonyms,
            timezone=timezone,
            today=today,
        )
        return ConfirmOutcome(
            name=name, stored_name=canonical, status="replaced", quantity_after=result.item.quantity
        )
    elif package is not None or existing["package_amount"] is not None:
        # Adding to a row where an amount is involved: both sides must have one, or the container count
        # and the amount would stop agreeing.
        if package is None:
            raise PantryEditError(
                "conflict",
                f"Your {canonical} has an amount ({existing['remaining_amount']:g} "
                f"{existing['package_unit']} left). Give this one's amount too, or choose Replace.",
            )
        if existing["package_amount"] is None:
            raise PantryEditError(
                "conflict",
                f"Your pantry already has {canonical} without an amount. Choose Replace to give it one, "
                "or edit that item first.",
            )
        assert quantity is not None
        await _add_package(pantry_db, existing, canonical, quantity, package[0], package[1])
        status = "increased"
        row_id = int(existing["id"])
    else:
        if quantity is not None and (problem := total_problem(existing["quantity"], quantity)):
            raise PantryEditError("conflict", problem)  # never write a sum a row cannot hold
        counted_both = quantity is not None and existing["quantity"] is not None
        # The same test cooking uses, so "bag" and "bags", or "count" and "piece", are one unit here too.
        if counted_both and unit and existing["unit"] and not units_comparable(unit, existing["unit"]):
            raise PantryEditError(
                "conflict",
                f"Your pantry counts {canonical} in {existing['unit']} and this is {unit}. Change the unit "
                "so they match, or choose Replace.",
            )
        await update_pantry(
            [_input(name, quantity, unit, category, item)],
            pantry_db=pantry_db,
            synonym_map=synonyms,
        )
        if unit is not None and not existing["unit"]:
            await pantry_db.execute("UPDATE pantry SET unit = ? WHERE id = ?", (unit, existing["id"]))
        status = "increased"
        row_id = int(existing["id"])

    if expiry and row_id is not None:
        await edit_pantry_item(
            row_id, expiry, pantry_db=pantry_db, synonym_map=synonyms, timezone=timezone, today=today
        )
    final = await pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = ?", (canonical,))
    return ConfirmOutcome(
        name=name,
        stored_name=canonical,
        status=status,
        quantity_after=final["quantity"] if final is not None else None,
    )


async def confirm_items(
    items: Sequence[ConfirmItem],
    *,
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
    timezone: str | None = None,
    today: date | None = None,
) -> ConfirmResult:
    """Writes the reviewed items, each independently, and reports every item's outcome.

    A new ingredient is inserted through update_pantry (the merge the Home path uses). An ingredient
        already in the pantry gets the quantity ADDED (mode "add", the default: what was just bought
        comes on top of what is there) or SET (mode "replace"). Printed or derived expiry dates are
        applied with edit_pantry_item. An item that cannot be written (a unit that conflicts with what
        is stored, a bad date) fails alone and says why; the rest are still written.
    """
    pantry_db = pantry_db or get_pantry_db()
    if len(items) > MAX_CONFIRM_ITEMS:
        raise PantryEditError("invalid", f"Confirm at most {MAX_CONFIRM_ITEMS} items at a time.", "items")
    try:
        today = today or today_in(resolve_timezone(timezone))
    except ExpiryInputError as exc:
        raise PantryEditError("invalid", str(exc), "timezone") from exc
    synonyms = synonym_map if synonym_map is not None else await load_synonym_map(get_recipe_db())

    outcomes: list[ConfirmOutcome] = []
    for item in items:
        try:
            outcomes.append(await _confirm_one(item, pantry_db, synonyms, timezone, today))
        except PantryEditError as exc:
            outcomes.append(
                ConfirmOutcome(name=item.name, stored_name=None, status="failed", error=exc.message)
            )
        except Exception:  # noqa: BLE001 - one bad item must not hide the others' results
            logger.error("pantry_confirm_item_failed", name=item.name, exc_info=True)
            outcomes.append(
                ConfirmOutcome(
                    name=item.name, stored_name=None, status="failed", error="That item could not be saved."
                )
            )
    return ConfirmResult(
        outcomes=outcomes,
        added_count=sum(o.status == "added" for o in outcomes),
        increased_count=sum(o.status == "increased" for o in outcomes),
        replaced_count=sum(o.status == "replaced" for o in outcomes),
        failed_count=sum(o.status == "failed" for o in outcomes),
    )
