"""The plan can be evaluated as though some pantry rows were gone, read only, so the Pantry page can say which
days a removal touches before the removal is confirmed."""

from __future__ import annotations

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.agent.meal_planner import _gather_context
from tests.test_agent.test_meal_planner import _standard_manager


def _row(item_id: int, name: str) -> dict[str, object]:
    return {"id": item_id, "name": name, "quantity": 2.0, "unit": None, "category": "produce"}


async def test_rows_named_in_the_what_if_are_not_in_the_pantry_the_plan_sees() -> None:
    manager = _standard_manager([("r0", "x")], missing={})
    rows = [_row(1, "tomato"), _row(2, "onion")]
    manager._responses[("pantry_manager", "get_pantry")] = ToolCallResult(
        success=True, data={"items": rows, "count": 2}
    )
    manager._responses[("pantry_manager", "flag_expiring")] = ToolCallResult(
        success=True, data={"items": [{**rows[0], "days_remaining": 1}], "count": 1}
    )

    names, expiring, _c, _r, _d, pantry_rows, _ratings = await _gather_context(manager, None)  # type: ignore[arg-type]
    assert names == ["tomato", "onion"] and "tomato" in expiring

    names, expiring, _c, _r, _d, pantry_rows, _ratings = await _gather_context(manager, None, {1})  # type: ignore[arg-type]
    assert names == ["onion"]
    assert [r["name"] for r in pantry_rows] == ["onion"]
    assert "tomato" not in expiring


async def test_asking_the_what_if_writes_nothing() -> None:
    manager = _standard_manager([("r0", "x")], missing={})
    await _gather_context(manager, None, {1, 2})  # type: ignore[arg-type]
    assert {tool for _s, tool, _a in manager.calls} <= {"get_pantry", "flag_expiring", "get_user_profile"}
