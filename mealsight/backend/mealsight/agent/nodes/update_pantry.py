"""update_pantry — writes vision-identified items to the real pantry
via the pantry_manager MCP server, then checks what's expiring soon —
regardless of whether THIS run's photo produced anything new, since
the pantry from prior runs still exists and still matters. Skips the
write when there's nothing to write (no photo, or a photo with nothing
identified) but never skips the expiring-items check.

Also reads the pantry back via get_pantry, after the write, into
state["pantry_items"] — the accumulated, persisted inventory (every
prior run's photo included, not just this run's). match_rank (node 7)
needs this: matching only against this run's own vision-verified items
made anything seen in an earlier photo invisible to ranking, even
though it's still physically in the fridge.
"""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from mealsight.agent.context import AgentContext
from mealsight.agent.state import MealSightState
from mealsight.config.settings import settings
from mealsight.pantry.expiring import split_usable_and_waste
from mealsight.perception.processor import to_pantry_item_inputs
from mealsight.utils.logging import get_logger
from mealsight.utils.plurals import count_noun

logger = get_logger("mealsight.agent.nodes.update_pantry")

NODE_NAME = "update_pantry"


async def _apply_pantry_update(
    state: MealSightState, runtime: Runtime[AgentContext]
) -> tuple[list[str], dict[str, Any] | None]:
    """The stream messages, and what this run wrote from the photo (None when it wrote nothing)."""
    vision = state.get("vision_result")
    if vision is None or not vision.identified_items:
        return [f"[{NODE_NAME}] No new items from a photo this run — checking the existing pantry."], None

    pantry_items = to_pantry_item_inputs(vision)
    # What the pantry held before this photo, so the page can say "your pantry was empty before this".
    before = await runtime.context.mcp.call_tool("pantry_manager", "get_pantry", _tz_args(state))
    held_before = (
        len(before.data.get("items", [])) if before.success and isinstance(before.data, dict) else None
    )
    result = await runtime.context.mcp.call_tool(
        "pantry_manager",
        "update_pantry",
        {"items": [item.model_dump(mode="json") for item in pantry_items]},
    )
    if not (result.success and isinstance(result.data, dict)):
        return [f"[{NODE_NAME}] Couldn't update the pantry: {result.error or 'unknown error'}."], None

    data = result.data
    details = data.get("details") or []
    written = {
        "identified_count": len(vision.identified_items),
        "added_count": int(data.get("added_count", 0)),
        "updated_count": int(data.get("updated_count", 0)),
        "pantry_before_count": held_before,
        "added": [
            {
                "name": str(d.get("canonical_name")),
                "quantity": d.get("quantity_after"),
                "unit": d.get("unit"),
                "text": d.get("quantity_text"),
            }
            for d in details
            if d.get("action") == "added"
        ],
        "updated": [
            {
                "name": str(d.get("canonical_name")),
                "before": d.get("quantity_before"),
                "after": d.get("quantity_after"),
                "unit": d.get("unit"),
                "before_text": d.get("quantity_before_text"),
                "after_text": d.get("quantity_text"),
            }
            for d in details
            if d.get("action") == "updated"
        ],
        "added_names": [str(d.get("canonical_name")) for d in details if d.get("action") == "added"],
        "updated_names": [str(d.get("canonical_name")) for d in details if d.get("action") == "updated"],
        # A count the photo gave as a fraction of something used whole (1.5 packets), rounded to a whole one.
        "rounded": [
            {"name": str(d.get("canonical_name")), "from": d["rounded_from"], "to": d.get("quantity_after")}
            for d in details
            if d.get("rounded_from") is not None
        ],
    }
    messages = [
        f"[{NODE_NAME}] Pantry updated: {count_noun(int(data.get('added_count', 0)), 'new item')}, "
        f"{count_noun(int(data.get('updated_count', 0)), 'quantity update')}."
    ]
    flagged = data.get("flagged_items") or []
    if flagged:
        names = ", ".join(item.get("name", "?") for item in flagged)
        messages.append(
            f"[{NODE_NAME}] {count_noun(len(flagged), 'pantry item')} haven't been seen in a while: {names}."
        )
    return messages, written


def _tz_args(state: MealSightState) -> dict[str, Any]:
    """The viewer's timezone for a pantry tool call, when the request carried one."""
    timezone = state.get("client_timezone")
    return {"timezone": timezone} if timezone else {}


async def _check_expiring(
    runtime: Runtime[AgentContext],
    state: MealSightState,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    result = await runtime.context.mcp.call_tool("pantry_manager", "flag_expiring", _tz_args(state))
    if not (result.success and isinstance(result.data, dict)):
        return [], [], [f"[{NODE_NAME}] Couldn't check expiring items: {result.error or 'unknown error'}."]

    usable, waste = split_usable_and_waste(result.data.get("items", []))
    messages: list[str] = []
    if usable:
        names = ", ".join(item.get("name", "?") for item in usable)
        messages.append(f"[{NODE_NAME}] {count_noun(len(usable), 'item')} expiring soon: {names}.")
    else:
        messages.append(f"[{NODE_NAME}] Nothing expiring soon.")
    if waste:
        names = ", ".join(f"{item.get('name', '?')} ({item['days_overdue']}d overdue)" for item in waste)
        messages.append(
            f"[{NODE_NAME}] {count_noun(len(waste), 'item')} more than "
            f"{settings.expired_grace_days} days past "
            f"their estimated shelf life, so they are treated as waste rather than ingredients to use "
            f"up: {names}. Log them as waste to clear them from the pantry."
        )
    return usable, waste, messages


async def _fetch_pantry_items(
    runtime: Runtime[AgentContext], state: MealSightState
) -> tuple[list[dict[str, Any]], list[str]]:
    result = await runtime.context.mcp.call_tool("pantry_manager", "get_pantry", _tz_args(state))
    if not (result.success and isinstance(result.data, dict)):
        return [], [f"[{NODE_NAME}] Couldn't read back the pantry: {result.error or 'unknown error'}."]

    items = result.data.get("items", [])
    return items, [f"[{NODE_NAME}] Pantry now has {count_noun(len(items), 'item')} on record."]


async def update_pantry(state: MealSightState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
    logger.info("node_started", node=NODE_NAME)

    if state.get("terminal"):
        logger.info("node_skipped", node=NODE_NAME, reason="terminal state")
        return {"stream_messages": [f"[{NODE_NAME}] Skipped — no usable input."]}

    pantry_update: dict[str, Any] | None = None
    try:
        update_messages, pantry_update = await _apply_pantry_update(state, runtime)
    except Exception:
        logger.error("update_pantry_write_unexpected_failure", exc_info=True)
        update_messages = [f"[{NODE_NAME}] Pantry update failed unexpectedly."]

    try:
        expiring_items, waste_candidates, expiring_messages = await _check_expiring(runtime, state)
    except Exception:
        logger.error("update_pantry_expiring_unexpected_failure", exc_info=True)
        expiring_items, waste_candidates, expiring_messages = (
            [],
            [],
            [f"[{NODE_NAME}] Expiring-item check failed unexpectedly."],
        )

    try:
        pantry_items, pantry_messages = await _fetch_pantry_items(runtime, state)
    except Exception:
        logger.error("update_pantry_read_back_unexpected_failure", exc_info=True)
        pantry_items, pantry_messages = [], [f"[{NODE_NAME}] Reading back the pantry failed unexpectedly."]

    logger.info("node_finished", node=NODE_NAME)
    return {
        "expiring_items": expiring_items,
        "waste_candidates": waste_candidates,
        "pantry_items": pantry_items,
        "pantry_update": pantry_update,
        "stream_messages": [*update_messages, *expiring_messages, *pantry_messages],
    }
