"""remove_items — decrements pantry quantities (from cooking, spoilage,
or any other consumption) and logs every removal to consumption_log.

Deterministic, no LLM calls.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from mealsight.db import get_pantry_db, get_recipe_db
from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import EMPTY_EPSILON, container_count, settle_amounts, snap_amount
from mealsight.pantry.models import RemovalDetail, RemovalItemInput, RemovalResult
from mealsight.pantry.unit_compat import COUNT_EXHAUSTED_BELOW, is_discrete


async def _draw_from_amount(
    pantry_db: Database, canonical: str, existing: Any, item: RemovalItemInput
) -> RemovalDetail:
    """Takes `amount_used` out of a packaged item's remaining amount; the container count follows from what is
    left (it only drops when a container's worth has gone). Over-drawing clamps at zero and reports the gap,
    exactly as a plain removal does. A row with nothing left is deleted."""
    assert item.amount_used is not None  # the caller checked
    package = float(existing["package_amount"])
    before_remaining = float(existing["remaining_amount"])
    containers_before = container_count(before_remaining, package)
    taken = min(item.amount_used, before_remaining)
    left = snap_amount(before_remaining - taken)
    emptied = left <= EMPTY_EPSILON
    containers_after = 0

    if emptied:
        await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (existing["id"],))
        left = 0.0
    else:
        # What is stored is what the one rule makes of what is left (the container count follows from it).
        settled = settle_amounts(
            quantity=None,
            package_amount=package,
            package_unit=str(existing["package_unit"]),
            remaining_amount=left,
            sizes_differ=existing["sizes_differ"],
        )
        containers_after = int(settled.quantity or 0)
        await pantry_db.execute(
            "UPDATE pantry SET remaining_amount = ?, quantity = ? WHERE id = ?",
            (settled.remaining_amount, settled.quantity, existing["id"]),
        )
    await pantry_db.execute(
        "INSERT INTO consumption_log (item_name, quantity_used, used_for_recipe, unit) VALUES (?, ?, ?, ?)",
        (canonical, taken, item.used_for_recipe, item.amount_unit),
    )
    return RemovalDetail(
        name=item.name,
        canonical_name=canonical,
        found=True,
        quantity_requested=float(containers_before),
        quantity_removed=float(containers_before - containers_after),
        quantity_remaining=float(containers_after),
        discrepancy=item.amount_used - taken,
        deleted=emptied,
        amount_unit=item.amount_unit,
        amount_requested=item.amount_used,
        amount_removed=taken,
        amount_remaining=left,
        containers_before=float(containers_before),
    )


async def _draw_containers(
    pantry_db: Database, canonical: str, existing: Any, item: RemovalItemInput
) -> RemovalDetail:
    """A removal BY COUNT from a row that tracks an amount: `quantity_used` is a number of containers, and it
    takes that share of what is left, whole or in part (1 of 3 containers takes a third of what is left, so
    the row keeps agreeing with itself: containers = ceil(left / size)). Taking every container empties and
    deletes the row. Asking for more containers than there are clamps, and reports the gap.

    It used to fall through to the plain-count branch, which lowered `quantity` and left `remaining_amount`
    where it was: two containers claimed against three containers' worth of amount."""
    package = float(existing["package_amount"])
    remaining = float(existing["remaining_amount"])
    containers = float(container_count(remaining, package))
    removed = min(item.quantity_used, containers)
    share = remaining if removed >= containers else remaining * removed / containers
    drawn = RemovalItemInput(
        name=item.name,
        quantity_used=0.0,
        used_for_recipe=item.used_for_recipe,
        amount_used=share,
        amount_unit=existing["package_unit"],
    )
    if share <= 0:  # nothing asked for: nothing changes, and nothing is logged as used
        return RemovalDetail(
            name=item.name,
            canonical_name=canonical,
            found=True,
            quantity_requested=item.quantity_used,
            quantity_removed=0.0,
            quantity_remaining=containers,
            discrepancy=item.quantity_used,
            deleted=False,
        )
    detail = await _draw_from_amount(pantry_db, canonical, existing, drawn)
    return detail.model_copy(
        update={
            "quantity_requested": item.quantity_used,
            "quantity_removed": removed,
            "discrepancy": item.quantity_used - removed,
        }
    )


async def remove_items(
    items: Sequence[RemovalItemInput],
    pantry_db: Database | None = None,
    synonym_map: Mapping[str, str] | None = None,
) -> RemovalResult:
    """Removes quantity_used of each item from the pantry.

    Removing more than is actually present clamps at zero rather than
    going negative: quantity_removed is capped at whatever was really
    there, and discrepancy reports how much of the request that clamp
    had to drop (0 when the full amount was available). A row whose
    quantity reaches zero or below is deleted outright, not left sitting
    at 0. Every removal — clamped or not — is recorded in
    consumption_log, with used_for_recipe when supplied.

    An item not found in the pantry at all is reported with found=False
    and the entire requested quantity as the discrepancy, and is not
    logged to consumption_log (there is nothing real to log removing).
    """
    pantry_db = pantry_db or get_pantry_db()
    if synonym_map is None:
        synonym_map = await load_synonym_map(get_recipe_db())

    details: list[RemovalDetail] = []

    for item in items:
        canonical = resolve_canonical(normalize_ingredient(item.name), synonym_map)
        existing = await pantry_db.fetch_one(
            "SELECT id, quantity, unit, package_amount, package_unit, remaining_amount, sizes_differ "
            "FROM pantry WHERE name = ?",
            (canonical,),
        )

        if existing is None:
            details.append(
                RemovalDetail(
                    name=item.name,
                    canonical_name=canonical,
                    found=False,
                    quantity_requested=item.quantity_used,
                    quantity_removed=0.0,
                    quantity_remaining=0.0,
                    discrepancy=item.quantity_used,
                    deleted=False,
                )
            )
            continue

        if (
            item.amount_used is not None
            and existing["remaining_amount"] is not None
            and existing["package_amount"]
            and existing["package_unit"] == item.amount_unit
        ):
            details.append(await _draw_from_amount(pantry_db, canonical, existing, item))
            continue

        if existing["package_amount"] is not None and existing["remaining_amount"] is not None:
            # A row that tracks an amount is never counted down on its own: the count is taken out of the
            # amount, so the two cannot disagree.
            details.append(await _draw_containers(pantry_db, canonical, existing, item))
            continue

        available = existing["quantity"] or 0.0
        actual_removed = min(item.quantity_used, available)
        remaining = available - actual_removed
        discrepancy = item.quantity_used - actual_removed
        # A countable row left with less than COUNT_EXHAUSTED_BELOW of one is used up: it would read as "0",
        # and repeated fractional cooking leaves such tails. What was really used is still logged below.
        deleted = remaining <= 0 or (is_discrete(existing["unit"]) and remaining < COUNT_EXHAUSTED_BELOW)

        if deleted:
            await pantry_db.execute("DELETE FROM pantry WHERE id = ?", (existing["id"],))
        else:
            await pantry_db.execute(
                "UPDATE pantry SET quantity = ? WHERE id = ?", (remaining, existing["id"])
            )

        # A row whose quantity was never known took off an amount nobody knows: logged as unknown (NULL),
        # not as a recorded use of zero.
        await pantry_db.execute(
            "INSERT INTO consumption_log (item_name, quantity_used, used_for_recipe) VALUES (?, ?, ?)",
            (canonical, None if existing["quantity"] is None else actual_removed, item.used_for_recipe),
        )

        details.append(
            RemovalDetail(
                name=item.name,
                canonical_name=canonical,
                found=True,
                quantity_requested=item.quantity_used,
                quantity_removed=actual_removed,
                quantity_remaining=0.0 if deleted else max(remaining, 0.0),
                discrepancy=discrepancy,
                deleted=deleted,
            )
        )

    return RemovalResult(details=details)
