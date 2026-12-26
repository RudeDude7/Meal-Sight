# ruff: noqa: E501  (long test names)
"""The Pantry page and the meal planner count days on the same calendar.

Both read the real pantry-manager tools through the in-memory MCP client, with the clock frozen at 8pm on 12 Dec in
New York (which is 1am on 13 Dec in UTC), the hour when the two calendars disagree."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from fastmcp import Client

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import _gather_context
from mealsight.db import get_pantry_db
from tests.test_mcp_servers.test_pantry_manager.conftest import insert_pantry_item

NEW_YORK = "America/New_York"
# 8pm 12 Dec in New York is 01:00 on 13 Dec in UTC.
FROZEN_UTC = datetime(2026, 12, 13, 1, 0, tzinfo=UTC)


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
        return FROZEN_UTC if tz is None else FROZEN_UTC.astimezone(tz)


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("mealsight.pantry.expiry.datetime", _FrozenDatetime)


class _Manager:
    """What the planner sees as its MCPClientManager: the real pantry tools, an empty profile."""

    def __init__(self, client: Client[Any]) -> None:
        self._client = client

    async def call_tool(
        self, server: str, tool: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if server == "user_intelligence":
            return ToolCallResult(success=True, data={})
        result = await self._client.call_tool(tool, arguments or {})
        return ToolCallResult(success=True, data=result.data)


async def _stage_cream() -> None:
    """Added 10 Dec, six day shelf life: it expires on 16 Dec. Expiring means 3 days or fewer to go."""
    await insert_pantry_item(name="cream", category="dairy", estimated_shelf_days=6, added_days_ago=0)
    await get_pantry_db().execute(
        "UPDATE pantry SET added_date = '2026-12-10 12:00:00', last_seen_date = '2026-12-10 12:00:00'"
    )


async def test_the_pantry_page_and_the_meal_plan_agree_near_local_midnight(mcp_client: Client[Any]) -> None:
    await _stage_cream()

    page = await mcp_client.call_tool("get_pantry", {"timezone": NEW_YORK})
    cream = page.data["items"][0]
    assert page.data["as_of_date"] == "2026-12-12" and page.data["timezone"] == NEW_YORK
    assert cream["days_remaining"] == 4, (
        "16 Dec is 4 days away on a New York calendar that is still on the 12th"
    )

    _pantry, expiring, *_ = await _gather_context(_Manager(mcp_client), NEW_YORK)  # type: ignore[arg-type]
    assert "cream" not in expiring, "4 days is not expiring soon (3 or fewer), so the plan does not chase it"


async def test_without_the_zone_both_fall_back_to_utc_and_still_agree_with_each_other(
    mcp_client: Client[Any],
) -> None:
    await _stage_cream()
    page = await mcp_client.call_tool("get_pantry", {})
    assert page.data["timezone"] == "UTC" and page.data["items"][0]["days_remaining"] == 3
    _pantry, expiring, *_ = await _gather_context(_Manager(mcp_client), None)  # type: ignore[arg-type]
    assert "cream" in expiring, "on the UTC calendar (already the 13th) it is 3 days out, so expiring"


async def test_the_disagreement_this_fixes_is_visible_when_only_one_side_has_the_zone(
    mcp_client: Client[Any],
) -> None:
    """The old behaviour, reproduced: the page in New York and a planner counting in UTC disagree on one item."""
    await _stage_cream()
    page = await mcp_client.call_tool("get_pantry", {"timezone": NEW_YORK})
    _pantry, expiring_utc, *_ = await _gather_context(_Manager(mcp_client), None)  # type: ignore[arg-type]
    page_says_expiring = page.data["items"][0]["days_remaining"] <= 3
    assert page_says_expiring is False and "cream" in expiring_utc


async def test_the_confirm_tool_writes_reviewed_items_through_the_real_server(
    mcp_client: Client[Any],
) -> None:
    result = await mcp_client.call_tool(
        "confirm_pantry_items",
        {
            "items": [
                {
                    "name": "kiwi",
                    "quantity": 4,
                    "unit": "count",
                    "category": "fruit",
                    "expiry_date": "2026-12-20",
                },
                {"name": "kiwi", "quantity": 2, "unit": "count", "category": "fruit"},
            ],
            "timezone": NEW_YORK,
        },
    )
    assert [o["status"] for o in result.data["outcomes"]] == ["added", "increased"]
    assert result.data["outcomes"][1]["quantity_after"] == 6.0
    row = (await mcp_client.call_tool("get_pantry", {"timezone": NEW_YORK})).data["items"][0]
    assert (row["expiry_source"], row["expiry_date"], row["quantity"]) == ("printed", "2026-12-20", 6.0)
