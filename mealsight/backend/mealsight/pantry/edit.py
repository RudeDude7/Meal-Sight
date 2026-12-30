"""edit_pantry_item / delete_items_by_id — editing and removing pantry rows by their id.

Why by id. remove_items addresses a row by NAME plus a quantity to take off, which is right for cooking
but wrong for fixing a pantry: a row with no quantity (vision often cannot tell) has nothing to subtract
and could not be removed at all, and a delta edit ("add 2 to whatever is there") is racy if the pantry
changed since the page loaded. These functions take the row id and set absolute values.

A rename goes through the same canonicalisation every other path uses (normalize_ingredient, then the
synonym table), because the pantry stores canonical names and the matcher, shelf-life table and category
rules all read them. So typing "pork" over "meat look like ham or pork" makes that row pork everywhere,
not just on screen.

Deterministic, no LLM calls.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry._datetime_utils import parse_sqlite_timestamp
from mealsight.pantry.aliases import record_correction
from mealsight.pantry.amounts import (
    EMPTY_EPSILON,
    PACKAGE_UNITS,
    IncoherentAmounts,
    container_count,
    settle_amounts,
    snap_amount,
    to_package_amount,
)
from mealsight.pantry.category import PANTRY_CATEGORIES, resolve_category
from mealsight.pantry.deduction import is_indivisible, whole_only_problem
from mealsight.pantry.expiry import (
    ExpiryInputError,
    check_expiry_date,
    derive_expiry,
    estimated_expiry,
    parse_iso_date,
    resolve_timezone,
    today_in,
)
from mealsight.pantry.limits import package_size_problem, quantity_problem, total_problem
from mealsight.pantry.models import DeleteItemOutcome, DeleteItemsResult, EditItemResult
from mealsight.pantry.query import row_to_item
from mealsight.pantry.shelf_life import load_shelf_life_map, resolve_shelf_life
from mealsight.utils.logging import get_logger
from mealsight.utils.names import clean_name

logger = get_logger("mealsight.pantry.edit")

MAX_NAME_LENGTH = 80
MAX_UNIT_LENGTH = 24
MANUFACTURE_FIELDS = frozenset({"manufactured_date", "duration_value", "duration_unit"})
EXPIRY_FIELDS = frozenset({"expiry_date"}) | MANUFACTURE_FIELDS
AMOUNT_FIELDS = frozenset({"package_amount", "package_unit", "remaining_amount"})
EDITABLE_FIELDS = frozenset({"name", "quantity", "unit", "category"}) | EXPIRY_FIELDS | AMOUNT_FIELDS
ESTIMATED_COLUMNS: dict[str, Any] = {
    "expiry_date": None,
    "expiry_source": "estimated",
    "manufactured_date": None,
    "duration_value": None,
    "duration_unit": None,
}


class PantryEditError(Exception):
    """A rejected edit. `code` is "not_found", "invalid" or "conflict"; `parameter` names the bad field."""

    def __init__(self, code: str, message: str, parameter: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.parameter = parameter


def _clean_changes(changes: Mapping[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(changes) - EDITABLE_FIELDS)
    if unknown:
        raise PantryEditError("invalid", f"Cannot edit {', '.join(unknown)}.", unknown[0])
    _check_expiry_shape(changes)
    cleaned: dict[str, Any] = {field: changes[field] for field in EXPIRY_FIELDS if field in changes}
    if "name" in changes:
        name = clean_name(str(changes["name"] or ""))
        if not name:
            raise PantryEditError("invalid", "A name is required.", "name")
        if len(name) > MAX_NAME_LENGTH:
            raise PantryEditError("invalid", f"Keep the name under {MAX_NAME_LENGTH} characters.", "name")
        cleaned["name"] = name
    if "quantity" in changes:
        quantity = changes["quantity"]
        if quantity is not None:
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, int | float)
                or not math.isfinite(quantity)
            ):
                raise PantryEditError("invalid", "Quantity must be a number.", "quantity")
            if quantity <= 0:
                raise PantryEditError(
                    "invalid",
                    "Quantity must be more than 0 (leave it blank if you don't know); use Remove to delete "
                    "the item.",
                    "quantity",
                )
            quantity = float(quantity)
            if problem := quantity_problem(quantity):
                raise PantryEditError("invalid", problem, "quantity")
        cleaned["quantity"] = quantity
    if "unit" in changes:
        unit = clean_name(str(changes["unit"] or ""))
        if len(unit) > MAX_UNIT_LENGTH:
            raise PantryEditError("invalid", f"Keep the unit under {MAX_UNIT_LENGTH} characters.", "unit")
        cleaned["unit"] = unit or None
    for field in ("package_amount", "remaining_amount"):
        if field in changes:
            value = changes[field]
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise PantryEditError("invalid", "An amount must be a number above 0.", field)
            if value is not None and (problem := quantity_problem(float(value), "The amount")):
                raise PantryEditError("invalid", problem, field)
            if (
                field == "package_amount"
                and value is not None
                and (problem := package_size_problem(float(value)))
            ):
                raise PantryEditError("invalid", problem, field)
            if field == "remaining_amount" and value is not None and float(value) < EMPTY_EPSILON:
                raise PantryEditError(
                    "invalid",
                    "Less than 0.01 g or ml left counts as none left. Use Remove to delete the item.",
                    field,
                )
            cleaned[field] = None if value is None else float(value)
    if "package_unit" in changes:
        package_unit = changes["package_unit"]
        if package_unit not in (None, *PACKAGE_UNITS):
            raise PantryEditError("invalid", "The amount's unit must be g or ml.", "package_unit")
        cleaned["package_unit"] = package_unit
    if "category" in changes:
        category = str(changes["category"] or "").strip().lower()
        if category not in PANTRY_CATEGORIES:
            raise PantryEditError(
                "invalid", f"Category must be one of {', '.join(PANTRY_CATEGORIES)}.", "category"
            )
        cleaned["category"] = category
    return cleaned


def _check_expiry_shape(changes: Mapping[str, Any]) -> None:
    """Either an expiry date, or a manufacture date with how long it lasts: never both, never half of one."""
    has_date = "expiry_date" in changes
    made = MANUFACTURE_FIELDS & set(changes)
    if has_date and made:
        raise PantryEditError(
            "invalid",
            "Give either the expiry date printed on the pack, or a manufacture date and how long it "
            "lasts, not both.",
            "expiry_date",
        )
    if made:
        values = [changes.get(field) for field in sorted(MANUFACTURE_FIELDS)]
        if len(made) != len(MANUFACTURE_FIELDS) or (
            any(v is None for v in values) and any(v is not None for v in values)
        ):
            raise PantryEditError(
                "invalid",
                "A manufacture date needs all three: the date it was made, how long it lasts, and the unit.",
                "manufactured_date",
            )


def _expiry_columns(cleaned: Mapping[str, Any], today: date) -> dict[str, Any] | None:
    """The pantry columns an expiry edit sets (None: this edit does not touch expiry).

    An expiry date typed from the pack becomes source "printed". A manufacture date plus a duration becomes
    "derived": the date is computed and the two inputs are kept so they can be shown and edited. Clearing
    returns the item to "estimated". Anything unusable raises PantryEditError naming the field."""
    try:
        if "expiry_date" in cleaned:
            raw = cleaned["expiry_date"]
            if raw in (None, ""):
                return dict(ESTIMATED_COLUMNS)
            expiry = check_expiry_date(parse_iso_date(raw, "The expiry date"), today)
            return {**ESTIMATED_COLUMNS, "expiry_date": expiry.isoformat(), "expiry_source": "printed"}
        if MANUFACTURE_FIELDS & set(cleaned):
            if cleaned["manufactured_date"] in (None, ""):
                return dict(ESTIMATED_COLUMNS)
            manufactured = parse_iso_date(cleaned["manufactured_date"], "The manufacture date")
            value, unit = cleaned["duration_value"], str(cleaned["duration_unit"]).strip().lower()
            expiry = derive_expiry(manufactured, value, unit, today)
            return {
                "expiry_date": expiry.isoformat(),
                "expiry_source": "derived",
                "manufactured_date": manufactured.isoformat(),
                "duration_value": value,
                "duration_unit": unit,
            }
    except ExpiryInputError as exc:
        field = "expiry_date" if "expiry_date" in cleaned else "manufactured_date"
        raise PantryEditError("invalid", str(exc), field) from exc
    return None


def validate_expiry_changes(changes: Mapping[str, Any], today: date) -> None:
    """Raises PantryEditError if these expiry changes would be refused, without touching anything.

    Callers that write a row and THEN set its expiry call this first, so a bad date cannot leave a
    half-written row behind."""
    cleaned = _clean_changes(changes)
    _expiry_columns(cleaned, today)


def _row_expiry(columns: Mapping[str, Any], added: str, shelf_days: int | None, tz: ZoneInfo) -> date | None:
    """The effective expiry date for a set of expiry columns on a row added at `added` (UTC timestamp)."""
    if columns["expiry_source"] in ("printed", "derived") and columns["expiry_date"]:
        return date.fromisoformat(columns["expiry_date"])
    return estimated_expiry(parse_sqlite_timestamp(added), shelf_days, tz)


def _resolve_amounts(
    row: Any, cleaned: Mapping[str, Any], quantity: float | None
) -> tuple[float | None, float | None, str | None, float | None]:
    """_resolve_core, then the two things a tracked row can never be: a fraction of a container, or counted
    in a measure. Both are refused here, once, whichever field of the edit caused them."""
    resolved = _resolve_core(row, cleaned, quantity)
    containers, package, package_unit, _remaining = resolved
    if package is None:
        return resolved
    if containers is not None and abs(containers - round(containers)) > 1e-9:
        raise PantryEditError(
            "invalid",
            f"This item has an amount, so it is counted in whole containers: {containers:g} is not a number "
            "of containers. To say how much is left, change the amount left instead.",
            "quantity",
        )
    new_unit = cleaned.get("unit")
    if new_unit and to_package_amount(1.0, str(new_unit)) is not None:
        raise PantryEditError(
            "invalid",
            f"This item is tracked in {package_unit}, counted in containers: its unit names the container "
            f"(a bag, a jar), not a measure like {new_unit}. Use a container word, or stop tracking the "
            "amount first.",
            "unit",
        )
    return resolved


def amount_disagreement(containers: float, size: float, unit: str, left: float) -> str:
    """The count, the size and what is left do not agree: said in the user's terms, not the constraint's.
    What they entered, what the containers hold, what that would mean, and the likeliest intent.

    "Left" is the TOTAL across every container (so 2 containers of 250 g hold 500 g and can have at most 500 g
    left), which is the reading people most often get wrong when more than one container is on screen."""
    held = containers * size
    plural = "s" if round(containers) != 1 else ""
    entered = (
        f"You entered {containers:g} container{plural} of {size:g} {unit} (holding {held:g} {unit} in all)"
    )
    if left > held + EMPTY_EPSILON:
        return (
            f"{entered} and {left:g} {unit} left, but you cannot have more left than they hold. "
            f'"Left" is the total across all containers: at most {held:g} {unit}.'
        )
    fits = container_count(left, size)
    if left <= size + EMPTY_EPSILON and containers > 1:
        guess = (
            f"If {left:g} {unit} is what is left in each one, enter the total, {left * containers:g} {unit}. "
        )
    else:
        guess = ""
    if fits < round(containers):
        floor = (round(containers) - 1) * size
        return (
            f"{entered} and {left:g} {unit} left in total, which fills {fits} container"
            f"{'s' if fits != 1 else ''} at most, not {containers:g}. {guess}"
            f"For {containers:g} containers, what is left has to be more than {floor:g} {unit} and at most "
            f"{held:g} {unit}; or change the number of containers to {fits}."
        )
    return (
        f"{entered} and {left:g} {unit} left in total, which does not fit that many containers. {guess}"
        f"Change the number of containers or what is left."
    )


def _resolve_core(
    row: Any, cleaned: Mapping[str, Any], quantity: float | None
) -> tuple[float | None, float | None, str | None, float | None]:
    """(quantity, package_amount, package_unit, remaining_amount) after this edit.

    Giving an amount to a row that had none starts tracking (remaining defaults to a full set of containers);
    clearing package_amount stops it. While tracked, quantity and remaining must agree (quantity =
    ceil(remaining / size)), so a bare change to the container count moves the remaining amount with it: one
    more container adds a full size, fewer containers cap what can be left.

    A SIZE SAYS WHAT A CONTAINER HOLDS, NOT HOW MUCH IS LEFT. Saying it again, or changing it, on a row that
    is already tracked leaves the remaining amount exactly as it was (the edit is refused, with nothing
    changed, if what is left no longer fits the new size). Only `remaining_amount` itself changes what is
    left. It used to reset a half-used container to full, so a size saved from a stale list or receipt
    quietly refilled the jar.
    """
    package, unit, remaining = row["package_amount"], row["package_unit"], row["remaining_amount"]
    if any(field in cleaned for field in AMOUNT_FIELDS):
        package = cleaned.get("package_amount", package)
        unit = cleaned.get("package_unit", unit)
        if package is None:
            return quantity, None, None, None
        if unit is None:
            raise PantryEditError("invalid", "Say whether the amount is in g or ml.", "package_unit")
        containers = quantity if quantity is not None else 1.0
        if "remaining_amount" in cleaned:
            remaining = cleaned["remaining_amount"]
        elif row["package_amount"] is None:
            remaining = containers * package  # newly given: full containers
        elif unit != row["package_unit"]:
            # What is left is a number of the OLD unit: there is no honest way to carry it into the new one.
            raise PantryEditError(
                "invalid",
                f"This item is tracked in {row['package_unit']}. To measure it in {unit}, say how much is "
                f"left in {unit} too.",
                "remaining_amount",
            )
        # Otherwise the row is already tracked in this unit: the size changes, what is left does not.
        if remaining is None:
            remaining = containers * package
        remaining = snap_amount(float(remaining))  # what is left is kept on the 0.01 grid (pantry.amounts)
        if remaining > containers * package + EMPTY_EPSILON or container_count(remaining, package) != round(
            containers
        ):
            raise PantryEditError(
                "invalid", amount_disagreement(containers, package, unit, remaining), "remaining_amount"
            )
        if problem := quantity_problem(float(remaining), "The amount"):
            raise PantryEditError("invalid", problem, "remaining_amount")
        return float(containers), float(package), unit, float(remaining)
    if package is not None and "quantity" in cleaned:
        if quantity is None:
            raise PantryEditError(
                "invalid", "This item has an amount, so it needs a number of containers.", "quantity"
            )
        old = float(row["quantity"] or 0.0)
        remaining = float(remaining or 0.0)
        remaining = (
            remaining + (quantity - old) * package if quantity > old else min(remaining, quantity * package)
        )
        remaining = snap_amount(remaining)
        if problem := quantity_problem(float(remaining), "The amount"):
            raise PantryEditError("invalid", problem, "quantity")
        return quantity, float(package), unit, remaining
    return quantity, package, unit, remaining


def _same_unit(a: str | None, b: str | None) -> bool:
    return (a or "").strip().lower() == (b or "").strip().lower()


async def edit_pantry_item(
    item_id: int,
    changes: Mapping[str, Any],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
    timezone: str | None = None,
    today: date | None = None,
) -> EditItemResult:
    """Applies name / quantity / unit / category / expiry changes to one pantry row, setting absolute values.

    Expiry: {"expiry_date": "YYYY-MM-DD"} records the date printed on the pack (source "printed");
    {"manufactured_date", "duration_value", "duration_unit"} records a manufacture date and how long it lasts
    and computes the expiry (source "derived"); {"expiry_date": None} goes back to the shelf-life estimate.
    `timezone` decides what "today" is for validating those dates and for the days_remaining in the result.

    Only the keys present in `changes` are touched; quantity may be None ("I don't know"). On a rename the
    new name is canonicalised exactly as a photo's would be, the category is re-derived from it (unless the
    same edit sets one) and the shelf life is re-estimated; added_date stays, since it is the same item.

    Renaming to a name another row already holds MERGES the two: that is what update_pantry already does
    with two sightings of one ingredient, and two rows with one canonical name would break every lookup by
    name. The surviving row is the existing one. Quantities add when the units agree (or one side has no
    unit or no quantity); different units on two real quantities are a "conflict" and nothing changes. The
    merged row keeps the earlier added_date, and the earlier of the two expiry dates (with its source),
    because the older stock is the one that spoils first.
    """
    pantry_db = pantry_db or get_pantry_db()
    cleaned = _clean_changes(changes)
    try:
        tz = resolve_timezone(timezone)
    except ExpiryInputError as exc:
        raise PantryEditError("invalid", str(exc), "timezone") from exc
    today = today or today_in(tz)
    expiry_change = _expiry_columns(cleaned, today)
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())
    shelf_life_map = await load_shelf_life_map(pantry_db)

    row = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))
    if row is None:
        raise PantryEditError("not_found", f"No pantry item found with id {item_id}.")
    previous_name = str(row["name"])
    typed_name = cleaned.get("name")

    new_name = (
        resolve_canonical(normalize_ingredient(typed_name), synonym_map)
        if typed_name is not None
        else previous_name
    )
    if typed_name is not None and not new_name:
        raise PantryEditError("invalid", "That name does not contain an ingredient.", "name")
    renamed = new_name != previous_name
    # The name as typed is shown back as typed; the match key (new_name) is what everything else looks up.
    new_display = (
        (typed_name if typed_name != new_name else None) if typed_name is not None else row["display_name"]
    )
    quantity_before = cleaned["quantity"] if "quantity" in cleaned else row["quantity"]
    quantity_after, package_amount, package_unit, remaining_amount = _resolve_amounts(
        row, cleaned, quantity_before
    )
    # Stating a size (or ending the tracking) says what a container IS, so "the sizes differ" stops applying.
    sizes_differ = (
        row["sizes_differ"] if "package_amount" not in cleaned and package_amount is not None else None
    )
    # Whatever the edit worked out, what is stored is what the one rule makes of it (a row that cannot be
    # stored coherently is refused here, before anything is written).
    try:
        settled = settle_amounts(
            quantity=quantity_after,
            package_amount=package_amount,
            package_unit=package_unit,
            remaining_amount=remaining_amount,
            sizes_differ=sizes_differ,
        )
    except IncoherentAmounts as exc:
        raise PantryEditError("invalid", str(exc)) from exc
    quantity_after = settled.quantity
    package_amount, package_unit = settled.package_amount, settled.package_unit
    remaining_amount, sizes_differ = settled.remaining_amount, settled.sizes_differ
    notes: list[str] = []
    if quantity_before is None and quantity_after is not None and package_amount is not None:
        # An amount per container needs a number of containers; "unknown" is not one, so it is one, and said.
        notes.append(
            f"You hadn't said how many there were, so this is recorded as 1 container of "
            f"{package_amount:g} {package_unit}. Change the quantity if that is wrong."
        )
    unit_after = cleaned["unit"] if "unit" in cleaned else row["unit"]
    was_whole_only = is_indivisible(previous_name, str(row["name"]), row["unit"])
    now_whole_only = is_indivisible(new_name, typed_name or str(row["name"]), unit_after)
    # The rule the cook applies, applied to what this edit would store: no fraction of something never split.
    # An edit that leaves an old fractional egg count alone (a new expiry date, say) goes through.
    checked = "quantity" in cleaned or (now_whole_only and not was_whole_only)
    problem = (
        whole_only_problem(
            quantity_after, canonical=new_name, raw_name=typed_name or str(row["name"]), unit=unit_after
        )
        if checked
        else None
    )
    if problem:
        raise PantryEditError("invalid", problem, "quantity")
    if renamed and row["vision_uncertain"]:
        # A correction of something vision was unsure about is remembered (and renaming back forgets it).
        await record_correction(pantry_db, row["vision_text"], new_name, synonym_map)

    quantity = quantity_after
    unit = cleaned["unit"] if "unit" in cleaned else row["unit"]
    if "category" in cleaned:
        category = cleaned["category"]
    elif renamed:
        category = resolve_category(new_name, shelf_life_map)
    else:
        category = row["category"]
    shelf_days = (
        resolve_shelf_life(new_name, category, shelf_life_map)
        if (renamed or category != row["category"])
        else row["estimated_shelf_days"]
    )

    own_expiry: dict[str, Any] = expiry_change or {key: row[key] for key in ESTIMATED_COLUMNS}
    other = (
        await pantry_db.fetch_one("SELECT * FROM pantry WHERE name = ? AND id != ?", (new_name, item_id))
        if renamed
        else None
    )
    if other is not None:
        if package_amount is not None or other["package_amount"] is not None:
            raise PantryEditError(
                "conflict",
                f"{new_name} is already in your pantry and one of the two has an amount, which cannot be "
                "merged. Delete one, or give both the same amount, then rename.",
            )
        if (
            quantity is not None
            and other["quantity"] is not None
            and not _same_unit(unit, other["unit"])
            and (unit or other["unit"])
        ):
            raise PantryEditError(
                "conflict",
                f"Your pantry already has {new_name} counted in {other['unit'] or 'no unit'}, and this "
                f"one is counted in {unit or 'no unit'}. Change the unit so they match, then rename.",
            )
        if quantity is not None and (problem := total_problem(other["quantity"], quantity)):
            raise PantryEditError("conflict", problem)
        merged_quantity = (
            (quantity or 0.0) + (other["quantity"] or 0.0)
            if (quantity is not None or other["quantity"] is not None)
            else None
        )
        merged_unit = other["unit"] or unit
        earlier = min(
            parse_sqlite_timestamp(row["added_date"]), parse_sqlite_timestamp(other["added_date"])
        ).strftime("%Y-%m-%d %H:%M:%S")
        later_seen = max(
            parse_sqlite_timestamp(row["last_seen_date"]), parse_sqlite_timestamp(other["last_seen_date"])
        ).strftime("%Y-%m-%d %H:%M:%S")
        merged_category = cleaned.get("category", other["category"])
        merged_shelf = (
            resolve_shelf_life(new_name, merged_category, shelf_life_map)
            if merged_category != other["category"]
            else other["estimated_shelf_days"]
        )
        # Keep whichever expiry comes first (and say where it came from): the older stock spoils first.
        other_expiry = {key: other[key] for key in ESTIMATED_COLUMNS}
        mine = _row_expiry(own_expiry, row["added_date"], shelf_days, tz)
        theirs = _row_expiry(other_expiry, other["added_date"], other["estimated_shelf_days"], tz)
        winner = own_expiry if mine is not None and (theirs is None or mine < theirs) else other_expiry
        merged_expiry = winner if winner["expiry_source"] != "estimated" else dict(ESTIMATED_COLUMNS)
        await pantry_db.execute(
            "UPDATE pantry SET quantity = ?, unit = ?, category = ?, estimated_shelf_days = ?, "
            "added_date = ?, last_seen_date = ?, expiry_date = ?, expiry_source = ?, manufactured_date = ?, "
            "duration_value = ?, duration_unit = ? WHERE id = ?",
            (
                merged_quantity,
                merged_unit,
                merged_category,
                merged_shelf,
                earlier,
                later_seen,
                merged_expiry["expiry_date"],
                merged_expiry["expiry_source"],
                merged_expiry["manufactured_date"],
                merged_expiry["duration_value"],
                merged_expiry["duration_unit"],
                other["id"],
            ),
        )
        await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (item_id,))
        survivor = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (other["id"],))
        assert survivor is not None
        logger.info("pantry_items_merged", kept_id=other["id"], removed_id=item_id, name=new_name)
        return EditItemResult(
            action="merged",
            previous_name=previous_name,
            typed_name=typed_name,
            name=new_name,
            merged_into_id=int(other["id"]),
            item=row_to_item(survivor, timezone, today),
        )

    unchanged = (
        new_name == previous_name
        and quantity == row["quantity"]
        and unit == row["unit"]
        and category == row["category"]
        and new_display == row["display_name"]
        and (package_amount, package_unit, remaining_amount, sizes_differ or None)
        == (row["package_amount"], row["package_unit"], row["remaining_amount"], row["sizes_differ"] or None)
        and own_expiry == {key: row[key] for key in ESTIMATED_COLUMNS}
    )
    if not unchanged:
        await pantry_db.execute(
            "UPDATE pantry SET name = ?, quantity = ?, unit = ?, category = ?, estimated_shelf_days = ?, "
            "expiry_date = ?, expiry_source = ?, manufactured_date = ?, duration_value = ?, "
            "duration_unit = ?, package_amount = ?, package_unit = ?, remaining_amount = ?, "
            "display_name = ?, sizes_differ = ? WHERE id = ?",
            (
                new_name,
                quantity,
                unit,
                category,
                shelf_days,
                own_expiry["expiry_date"],
                own_expiry["expiry_source"],
                own_expiry["manufactured_date"],
                own_expiry["duration_value"],
                own_expiry["duration_unit"],
                package_amount,
                package_unit,
                remaining_amount,
                new_display,
                sizes_differ,
                item_id,
            ),
        )
    updated = await pantry_db.fetch_one("SELECT * FROM pantry WHERE id = ?", (item_id,))
    assert updated is not None
    return EditItemResult(
        action="unchanged" if unchanged else "updated",
        previous_name=previous_name,
        typed_name=typed_name,
        name=new_name,
        merged_into_id=None,
        item=row_to_item(updated, timezone, today),
        notes=notes,
    )


async def delete_items_by_id(item_ids: Sequence[int], pantry_db: Database | None = None) -> DeleteItemsResult:
    """Deletes each row by id, independently, and reports every row's outcome.

    A row with no quantity deletes like any other (that was the bug this replaces). Rows are deleted one at a
    time and one failing does not stop the rest, so a partial failure is possible and is reported per id:
    "deleted", "not_found" (already gone: another tab or a cook removed it first) or "failed" with the reason.
    Deleting a wrongly-identified item is a correction, not consumption, so nothing is written to
    consumption_log (remove_items, which cooking uses, does log).
    """
    pantry_db = pantry_db or get_pantry_db()
    outcomes: list[DeleteItemOutcome] = []
    for item_id in dict.fromkeys(item_ids):
        try:
            row = await pantry_db.fetch_one("SELECT id, name FROM pantry WHERE id = ?", (item_id,))
            if row is None:
                outcomes.append(DeleteItemOutcome(id=item_id, name=None, status="not_found"))
                continue
            await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (item_id,))
            outcomes.append(DeleteItemOutcome(id=item_id, name=str(row["name"]), status="deleted"))
        except Exception:  # noqa: BLE001 - one bad row must not hide the others' results
            logger.error("pantry_delete_failed", item_id=item_id, exc_info=True)
            outcomes.append(
                DeleteItemOutcome(
                    id=item_id, name=None, status="failed", error="That item could not be deleted."
                )
            )
    return DeleteItemsResult(
        outcomes=outcomes,
        deleted_count=sum(o.status == "deleted" for o in outcomes),
        not_found_count=sum(o.status == "not_found" for o in outcomes),
        failed_count=sum(o.status == "failed" for o in outcomes),
    )
