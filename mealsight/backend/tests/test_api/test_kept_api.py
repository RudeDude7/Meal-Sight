"""GET /api/kept: how far the pantry is from the recommendation being worked toward, measured against the
pantry."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from mealsight.agent.mcp_client import ToolCallResult
from tests.test_api.test_app import FakeManager, running_client


def _kept(age_days: int = 0) -> dict[str, Any]:
    made = (datetime.now(UTC) - timedelta(days=age_days)).replace(tzinfo=None).isoformat()
    return {
        "session_id": "s1",
        "recipe_id": "r1",
        "recipe_name": "Pierogi",
        "servings": 2,
        "item_names": ["flour", "sour cream", "baking powder", "butter"],
        "kept_at": made,
    }


def _manager(
    *,
    kept: dict[str, Any] | None,
    missing: list[str],
    can_cook: bool,
    recipe_exists: bool = True,
    pantry: list[str] | None = None,
) -> FakeManager:
    recipe = (
        ToolCallResult(success=True, data={"id": "r1"})
        if recipe_exists
        else ToolCallResult(success=True, data={"error": "not_found", "message": "gone"})
    )
    return FakeManager(
        responses={
            ("pantry_manager", "get_kept_recommendation"): ToolCallResult(success=True, data={"kept": kept}),
            ("recipe_engine", "get_recipe"): recipe,
            ("pantry_manager", "get_pantry"): ToolCallResult(
                success=True,
                data={
                    "items": [
                        {"name": n, "days_remaining": 10, "estimated_shelf_days": 20} for n in pantry or []
                    ]
                },
            ),
            ("recipe_engine", "match_ingredients"): ToolCallResult(
                success=True,
                data={
                    "match_score": 0.8,
                    "can_cook": can_cook,
                    "missing_items": [{"name": m, "importance": "important"} for m in missing],
                    "critical_missing": [],
                },
            ),
        }
    )


async def _get(manager: FakeManager) -> dict[str, Any]:
    async with running_client(manager) as (client, _m):
        response = await client.get("/api/kept")
    assert response.status_code == 200
    return response.json()  # type: ignore[no-any-return]


async def test_nothing_kept_is_null() -> None:
    assert await _get(_manager(kept=None, missing=[], can_cook=False)) == {"kept": None}


async def test_progress_counts_the_items_the_pantry_now_has_and_names_the_rest() -> None:
    body = await _get(
        _manager(
            kept=_kept(), missing=["baking powder", "butter"], can_cook=False, pantry=["flour", "sour cream"]
        )
    )

    assert (body["have"], body["total"]) == (2, 4)
    assert body["still_needed"] == ["baking powder", "butter"]
    assert body["ready"] is False and body["recipe_exists"] is True


async def test_it_is_ready_when_the_recipe_can_be_cooked_from_the_pantry() -> None:
    body = await _get(_manager(kept=_kept(), missing=[], can_cook=True, pantry=["flour", "butter"]))
    assert (body["have"], body["total"], body["ready"]) == (4, 4, True)
    assert body["still_needed"] == [] and body["newly_missing"] == []


async def test_what_the_recipe_needs_now_that_it_did_not_is_reported_not_hidden() -> None:
    body = await _get(_manager(kept=_kept(), missing=["egg"], can_cook=False))
    assert body["newly_missing"] == ["egg"] and body["have"] == 4  # something the pantry had has gone


async def test_a_removed_recipe_is_reported_and_the_commitment_is_still_there() -> None:
    body = await _get(_manager(kept=_kept(), missing=[], can_cook=False, recipe_exists=False))
    assert (
        body["recipe_exists"] is False and body["ready"] is False and body["kept"]["recipe_name"] == "Pierogi"
    )


async def test_how_long_it_has_been_kept_is_reported_and_nothing_expires() -> None:
    body = await _get(_manager(kept=_kept(age_days=9), missing=["butter"], can_cook=False))
    assert body["age_days"] == 9 and body["kept"] is not None


async def test_keeping_sends_the_recommendations_items_and_asks_the_server_to_replace_only_when_told() -> (
    None
):
    manager = _manager(kept=None, missing=[], can_cook=False)
    manager._responses[("pantry_manager", "keep_recommendation")] = ToolCallResult(
        success=True, data={"kept": _kept(), "list": {"id": 1, "sections": []}}
    )
    body = {
        "session_id": "s1",
        "recipe_id": "r1",
        "recipe_name": "Pierogi",
        "servings": 2,
        "replace": True,
        "sections": [
            {
                "section": "pantry",
                "items": [
                    {
                        "name": "flour",
                        "quantities": [],
                        "needed_for": ["Pierogi"],
                        "importance": "important",
                        "section": "pantry",
                        "is_staple": False,
                        "verify_note": None,
                        "checked": False,
                    }
                ],
            }
        ],
    }
    async with running_client(manager) as (client, _m):
        response = await client.post("/api/kept", json=body)

    assert response.status_code == 200
    args = next(a for _s, tool, a in manager.calls if tool == "keep_recommendation")
    assert args["replace"] is True and args["info"]["item_names"] == ["flour"]
