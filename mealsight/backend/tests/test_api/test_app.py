"""Tests for mealsight.api against a real FastAPI app + httpx.AsyncClient
(ASGI transport, no real network) — but a FAKE MCPClientManager and a
FAKE health-check http client, the exact same "no real MCP servers or
providers" convention mealsight.agent's own node tests already use
(FakeMCP in tests/test_agent/test_nodes.py). run_recommendation itself
is monkeypatched for these tests too: exercising the real agent graph
belongs to tests/test_agent, not here — this file tests the API layer's
OWN behavior (status codes, session polling, validation, rate limiting,
proxying, error shape), not agent correctness.
"""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from io import BytesIO
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image

from mealsight.agent.mcp_client import EXPECTED_TOOLS, ToolCallResult
from mealsight.api.app import create_app
from mealsight.api.health import reset_provider_cache
from mealsight.api.idempotency import IdempotencyStore
from mealsight.api.rate_limit import SubmissionRateLimiter
from mealsight.api.sessions import SessionStore
from mealsight.config.settings import settings


@pytest.fixture(autouse=True)
def _reset_health_cache() -> None:
    # mealsight.api.health's own reachability cache is a module-level
    # dict, deliberately shared across real requests within one running
    # process — but that means it's also shared across TESTS in this
    # same pytest process unless reset, which would let one test's
    # cached "up" leak into a later test that specifically wants to
    # observe "down".
    reset_provider_cache()


# importlib, not a plain import — matches this project's own established
# reason for it (tests/test_agent/test_nodes.py's own comment): a
# package __init__ re-exporting a submodule's attribute would otherwise
# shadow a plain `import ... as x`, though mealsight.api.routers has no
# such re-export today. Used consistently anyway for monkeypatching the
# actual module object, not whatever name happens to be bound in it.
recommend_module = importlib.import_module("mealsight.api.routers.recommend")

DEFAULT_INVENTORY: dict[str, list[str]] = {
    "recipe_engine": [
        "search_recipes",
        "get_recipe",
        "match_ingredients",
        "scale_recipe",
        "calculate_nutrition",
        "find_substitutions",
        "get_recipe_by_ingredients",
    ],
    "pantry_manager": [
        "update_pantry",
        "get_pantry",
        "remove_items",
        "flag_expiring",
        "create_grocery_list",
        "get_grocery_list",
        "set_plan_grocery_list",
        "set_grocery_item_checked",
        "add_grocery_item",
        "edit_grocery_item",
        "remove_grocery_items",
        "restore_grocery_items",
        "get_grocery_suggestions",
        "dismiss_grocery_suggestions",
        "stock_grocery_items",
        "keep_recommendation",
        "get_kept_recommendation",
        "drop_kept_recommendation",
        "finish_kept_recommendation",
        "log_waste",
        "get_waste_stats",
        "edit_pantry_item",
        "delete_pantry_items",
        "confirm_pantry_items",
        "list_pantry_aliases",
        "forget_pantry_alias",
    ],
    "user_intelligence": [
        "get_user_profile",
        "update_preferences",
        "remove_preference",
        "log_meal",
        "rate_meal",
        "get_meal_history",
        "check_repetition",
        "get_context_signals",
        "record_interaction",
        "get_interaction_history",
        "get_taste_insights",
    ],
}


class FakeManager:
    """Stands in for MCPClientManager — same shape as tests/test_agent's
    own FakeMCP, plus list_tool_inventory for the health check."""

    def __init__(
        self,
        responses: dict[tuple[str, str], ToolCallResult] | None = None,
        inventory: dict[str, list[str]] | None = None,
    ) -> None:
        self._responses = responses or {}
        self._inventory = inventory if inventory is not None else DEFAULT_INVENTORY
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self, server: str, tool_name: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        self.calls.append((server, tool_name, arguments or {}))
        return self._responses.get((server, tool_name), ToolCallResult(success=False, error="unconfigured"))

    async def list_tool_inventory(self) -> dict[str, list[str]]:
        return self._inventory

    async def probe(self, server: str, timeout: float = 3.0) -> dict[str, Any]:
        found = set(self._inventory.get(server, []))
        missing = EXPECTED_TOOLS[server] - found  # type: ignore[index]
        return {
            "status": "up" if not missing else "down",
            "tool_count": len(found),
            **({"missing_tools": sorted(missing)} if missing else {}),
        }


class FakeHealthHttpClient:
    """Stands in for the health check's own httpx.AsyncClient — no real
    network call to Mistral/Groq."""

    def __init__(self, status_code: int = 200) -> None:
        self._status_code = status_code

    async def get(
        self, url: str, headers: dict[str, str] | None = None, timeout: float | None = None
    ) -> httpx.Response:
        return httpx.Response(self._status_code, request=httpx.Request("GET", url))


def _lifespan_with(manager: FakeManager, rate_limit: int = 100, http_status: int = 200) -> Any:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.mcp_manager = manager
        app.state.sessions = SessionStore()
        app.state.rate_limiter = SubmissionRateLimiter(limit=rate_limit)
        app.state.health_http_client = FakeHealthHttpClient(status_code=http_status)
        app.state.idempotency_store = IdempotencyStore()
        yield

    return lifespan


@asynccontextmanager
async def running_client(
    manager: FakeManager | None = None, rate_limit: int = 100, http_status: int = 200
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeManager]]:
    manager = manager or FakeManager()
    lifespan_override = _lifespan_with(manager, rate_limit=rate_limit, http_status=http_status)
    app = create_app(lifespan_override=lifespan_override)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield client, manager


def _tiny_png_bytes() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (200, 200), color=(200, 100, 50)).save(buffer, format="PNG")
    return buffer.getvalue()


def _search_recipes_ok(total_matched: int = 250) -> ToolCallResult:
    return ToolCallResult(success=True, data={"results": [], "total_matched": total_matched})


# --------------------------------------------------------------------
# /health
# --------------------------------------------------------------------


async def test_health_reports_all_servers() -> None:
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager) as (client, _manager):
        response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["mcp_servers"]["recipe_engine"] == {"status": "up", "tool_count": 7}
    assert body["mcp_servers"]["pantry_manager"]["status"] == "up"
    assert body["mcp_servers"]["user_intelligence"]["status"] == "up"
    assert body["providers"]["mistral"]["status"] == "up"
    assert body["providers"]["groq"]["status"] == "up"
    assert body["recipe_database"] == {"status": "up", "recipe_count": 250}


async def test_health_reports_demo_capacity_from_the_live_limiter_and_active_runs() -> None:
    """A visitor is told how often the provider lets a request start and how many runs are ahead of them."""
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager) as (client, _manager):
        idle = (await client.get("/health")).json()["demo"]
        sessions = client._transport.app.state.sessions  # type: ignore[attr-defined]
        running = sessions.create()
        done = sessions.create()
        sessions.mark_running(running.session_id, running.session_id)
        sessions.mark_complete(done.session_id, {})
        busy = (await client.get("/health")).json()["demo"]

    assert idle["active_runs"] == 0
    assert busy["active_runs"] == 1, "a finished run is not ahead of anyone"
    assert busy["seconds_between_requests"] == round(
        1 / settings.get_rate_limit(settings.REASONING_MODEL).rps, 1
    )
    assert busy["requests_per_minute"] == 2  # a burst of two goes straight through: the notice says so


async def test_health_returns_503_when_a_server_is_missing_tools() -> None:
    incomplete_inventory = {**DEFAULT_INVENTORY, "pantry_manager": ["get_pantry"]}
    manager = FakeManager(
        responses={("recipe_engine", "search_recipes"): _search_recipes_ok()},
        inventory=incomplete_inventory,
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["mcp_servers"]["pantry_manager"]["status"] == "down"


async def test_health_returns_503_when_a_provider_is_unreachable() -> None:
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager, http_status=500) as (client, _manager):
        response = await client.get("/health")

    assert response.status_code == 503
    assert response.json()["providers"]["mistral"]["status"] == "down"


# --------------------------------------------------------------------
# POST /api/recommend, GET /api/recommend/{session_id}
# --------------------------------------------------------------------


async def test_recommend_accepts_multipart_and_returns_202_with_session_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        return {"final_response": "Fake recipe response", "stream_messages": ["done"]}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)

    async with running_client() as (client, _manager):
        response = await client.post(
            "/api/recommend",
            data={"text": "something quick and vegetarian"},
            files={"image": ("photo.png", _tiny_png_bytes(), "image/png")},
        )

    assert response.status_code == 202
    body = response.json()
    assert "session_id" in body
    assert body["status"] == "pending"
    assert body["websocket_url"] == f"/ws/{body['session_id']}"


async def test_recommend_accepts_an_iphone_mpo_and_hands_the_pipeline_a_single_frame_jpeg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from io import BytesIO
    from pathlib import Path

    from PIL import Image

    seen: dict[str, Any] = {}

    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)
    mpo = (Path(__file__).resolve().parents[1] / "fixtures" / "iphone_hdr_fridge.jpg").read_bytes()
    assert Image.open(BytesIO(mpo)).format == "MPO"

    async with running_client() as (client, _manager):
        response = await client.post("/api/recommend", files={"image": ("IMG_0042.jpg", mpo, "image/jpeg")})
        await asyncio.sleep(0.1)

    assert response.status_code == 202, response.text
    sent = seen["image_bytes"]
    with Image.open(BytesIO(sent)) as img:
        img.load()
        assert (img.format, getattr(img, "n_frames", 1)) == ("JPEG", 1)


async def test_recommend_still_rejects_an_unsupported_photo_with_wording_that_says_what_to_do() -> None:
    from io import BytesIO

    from PIL import Image

    gif = BytesIO()
    Image.new("RGB", (400, 400)).save(gif, format="GIF")
    async with running_client() as (client, _manager):
        response = await client.post(
            "/api/recommend", files={"image": ("photo.jpg", gif.getvalue(), "image/jpeg")}
        )
    assert response.status_code == 400
    message = response.json()["error"]["message"] if "error" in response.json() else response.text
    assert "GIF" in message and "export or share it as JPEG" in message


async def test_recommend_polling_returns_pending_then_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        await asyncio.sleep(0.1)
        return {"final_response": "Fake recipe response", "stream_messages": ["done"]}

    monkeypatch.setattr(recommend_module, "run_recommendation", slow_fake_run_recommendation)

    async with running_client() as (client, _manager):
        start_response = await client.post("/api/recommend", data={"text": "anything quick"})
        session_id = start_response.json()["session_id"]

        immediate_poll = await client.get(f"/api/recommend/{session_id}")
        assert immediate_poll.json()["status"] in {"pending", "running"}

        await asyncio.sleep(0.25)

        final_poll = await client.get(f"/api/recommend/{session_id}")
        final_body = final_poll.json()
        assert final_body["status"] == "complete"
        assert final_body["result"]["final_response"] == "Fake recipe response"


async def test_recommend_zero_modalities_returns_400() -> None:
    async with running_client() as (client, _manager):
        response = await client.post("/api/recommend", data={})

    assert response.status_code == 400
    assert response.json()["code"] == "no_input_provided"


async def test_recommend_unknown_session_returns_404() -> None:
    async with running_client() as (client, _manager):
        response = await client.get("/api/recommend/does-not-exist")

    assert response.status_code == 404


def test_reject_oversized_rejects_before_reading_body() -> None:
    from mealsight.api.errors import APIError
    from mealsight.api.routers.recommend import MAX_REQUEST_BYTES, _reject_oversized

    class FakeRequest:
        headers = {"content-length": str(MAX_REQUEST_BYTES + 1)}

    with pytest.raises(APIError) as exc_info:
        _reject_oversized(FakeRequest())  # type: ignore[arg-type]
    assert exc_info.value.status_code == 413


async def test_rate_limit_fires(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)

    async with running_client(rate_limit=1) as (client, _manager):
        first = await client.post("/api/recommend", data={"text": "first request"})
        second = await client.post("/api/recommend", data={"text": "second request"})

    assert first.status_code == 202
    assert second.status_code == 429
    assert second.json()["code"] == "rate_limited"


# --------------------------------------------------------------------
# proxy endpoints
# --------------------------------------------------------------------


async def test_pantry_get_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "get_pantry"): ToolCallResult(
                success=True, data={"items": [{"id": 1, "name": "onion"}], "count": 1}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/pantry")

    assert response.status_code == 200
    assert response.json() == {"items": [{"id": 1, "name": "onion"}], "count": 1}


async def test_pantry_reads_pass_the_viewers_timezone_to_the_tools() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "get_pantry"): ToolCallResult(
                success=True,
                data={"items": [], "count": 0, "as_of_date": "2026-12-12", "timezone": "Asia/Tokyo"},
            ),
            ("pantry_manager", "flag_expiring"): ToolCallResult(success=True, data={"items": [], "count": 0}),
        }
    )
    async with running_client(manager) as (client, _manager):
        pantry = await client.get("/api/pantry", params={"timezone": "Asia/Tokyo"})
        await client.get("/api/pantry/expiring", params={"timezone": "Asia/Tokyo"})
        await client.patch(
            "/api/pantry/3", params={"timezone": "Asia/Tokyo"}, json={"expiry_date": "2026-12-30"}
        )

    assert pantry.json()["as_of_date"] == "2026-12-12", "the response says which date it counted from"
    sent = {tool: args for _, tool, args in manager.calls}
    assert sent["get_pantry"]["timezone"] == "Asia/Tokyo"
    assert sent["flag_expiring"]["timezone"] == "Asia/Tokyo"
    assert sent["edit_pantry_item"] == {
        "item_id": 3,
        "changes": {"expiry_date": "2026-12-30"},
        "timezone": "Asia/Tokyo",
    }


async def test_recommend_hands_the_viewers_timezone_to_the_run_and_rejects_a_bad_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)
    async with running_client() as (client, _manager):
        ok = await client.post("/api/recommend", data={"text": "dinner", "timezone": "America/New_York"})
        await asyncio.sleep(0.1)
        bad = await client.post("/api/recommend", data={"text": "dinner", "timezone": "Mars/Base"})

    assert ok.status_code == 202 and seen["timezone"] == "America/New_York"
    assert bad.status_code == 400 and "timezone" in bad.text


pantry_router_module = importlib.import_module("mealsight.api.routers.pantry")


def _vision(*names: str, note: str | None = None) -> Any:
    from mealsight.perception.models import IdentifiedItem, VisionPerception

    items = [
        IdentifiedItem(
            name=n, quantity=2.0, unit="count", category="fruit", freshness=None, confidence="high"
        )
        for n in names
    ]
    return VisionPerception(
        identified_items=items, total_items_found=len(items), photo_quality="clear", notes=note
    )


def _fake_proposal(names: list[str]) -> Any:
    from datetime import date

    from mealsight.pantry.capture import ProposedItem, ScanProposal

    items = [
        ProposedItem(
            name=n,
            quantity=2.0,
            unit="count",
            category="fruit",
            freshness=None,
            confidence="high",
            estimated_shelf_days=7,
            estimated_expiry_date=date(2026, 12, 19),
            existing=None,
        )
        for n in names
    ]
    return ScanProposal(
        items=items,
        identified_count=len(items),
        crowded=len(items) >= 8,
        as_of_date=date(2026, 12, 12),
        timezone="UTC",
    )


def _patch_scan(monkeypatch: pytest.MonkeyPatch, names: list[str], note: str | None = None) -> None:
    async def fake_analyze(_photo: bytes, **_kw: Any) -> Any:
        return _vision(*names, note=note)

    async def fake_propose(detected: Any, **_kw: Any) -> Any:
        return _fake_proposal([d.name for d in detected])

    monkeypatch.setattr(pantry_router_module, "analyze_fridge_photo", fake_analyze)
    monkeypatch.setattr(pantry_router_module, "propose_items", fake_propose)


async def test_a_scan_proposes_items_and_a_ticket_and_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_scan(monkeypatch, ["banana", "lime"])
    manager = FakeManager()
    async with running_client(manager) as (client, _manager):
        response = await client.post(
            "/api/pantry/scan", files={"image": ("shop.png", _tiny_png_bytes(), "image/png")}
        )

    body = response.json()
    assert response.status_code == 200, response.text
    assert [i["name"] for i in body["items"]] == ["banana", "lime"]
    assert body["scan_id"] and body["vision_failed"] is False and body["crowded"] is False
    assert manager.calls == [], "a scan makes no pantry call at all: nothing is written"


async def test_a_scan_that_finds_nothing_is_not_a_failure_but_an_unreachable_model_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mealsight.perception.processor import VISION_UNAVAILABLE_NOTE

    png = {"image": ("shop.png", _tiny_png_bytes(), "image/png")}
    _patch_scan(monkeypatch, [], note="No food visible.")
    async with running_client() as (client, _manager):
        nothing = (await client.post("/api/pantry/scan", files=png)).json()
    assert (
        nothing["items"] == [] and nothing["vision_failed"] is False and nothing["note"] == "No food visible."
    )
    assert nothing["scan_id"], "an empty scan still gets a ticket, so the user can add items by hand"

    _patch_scan(monkeypatch, [], note=VISION_UNAVAILABLE_NOTE)
    async with running_client() as (client, _manager):
        down = (await client.post("/api/pantry/scan", files=png)).json()
    assert down["vision_failed"] is True


async def test_a_crowded_scan_is_flagged_and_still_returns_every_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_scan(monkeypatch, [f"item{i}" for i in range(20)])
    async with running_client() as (client, _manager):
        body = (
            await client.post("/api/pantry/scan", files={"image": ("s.png", _tiny_png_bytes(), "image/png")})
        ).json()
    assert len(body["items"]) == 20 and body["crowded"] is True


async def test_a_scan_rejects_an_unreadable_photo_before_any_vision_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: list[bool] = []

    async def should_not_run(*_a: Any, **_k: Any) -> Any:
        called.append(True)

    monkeypatch.setattr(pantry_router_module, "analyze_fridge_photo", should_not_run)
    async with running_client() as (client, _manager):
        response = await client.post(
            "/api/pantry/scan", files={"image": ("x.jpg", b"not an image", "image/jpeg")}
        )
    assert response.status_code == 400 and called == []


async def test_confirm_spends_the_ticket_so_the_same_groceries_cannot_be_added_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_scan(monkeypatch, ["banana"])
    done = {
        "outcomes": [
            {
                "name": "banana",
                "stored_name": "banana",
                "status": "added",
                "quantity_after": 2.0,
                "error": None,
            }
        ],
        "added_count": 1,
        "increased_count": 0,
        "replaced_count": 0,
        "failed_count": 0,
    }
    manager = FakeManager(
        responses={("pantry_manager", "confirm_pantry_items"): ToolCallResult(success=True, data=done)}
    )
    async with running_client(manager) as (client, _manager):
        scan = (
            await client.post("/api/pantry/scan", files={"image": ("s.png", _tiny_png_bytes(), "image/png")})
        ).json()
        body = {
            "scan_id": scan["scan_id"],
            "items": [{"name": "banana", "quantity": 2, "unit": "count", "category": "fruit"}],
        }
        first = await client.post("/api/pantry/confirm", json=body)
        second = await client.post("/api/pantry/confirm", json=body)
        stranger = await client.post("/api/pantry/confirm", json={**body, "scan_id": "never-issued"})

    assert first.status_code == 200 and "next_scan_id" not in first.json()
    assert second.status_code == 409 and second.json()["code"] == "scan_already_used"
    assert stranger.status_code == 409
    writes = [t for _, t, _ in manager.calls if t == "confirm_pantry_items"]
    assert len(writes) == 1, "only the first confirmation reached the pantry"


async def test_a_partial_failure_hands_back_a_fresh_ticket_for_just_the_failed_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_scan(monkeypatch, ["flour", "kiwi"])
    partial = {
        "outcomes": [
            {
                "name": "flour",
                "stored_name": None,
                "status": "failed",
                "quantity_after": None,
                "error": "unit conflict",
            },
            {"name": "kiwi", "stored_name": "kiwi", "status": "added", "quantity_after": 2.0, "error": None},
        ],
        "added_count": 1,
        "increased_count": 0,
        "replaced_count": 0,
        "failed_count": 1,
    }
    manager = FakeManager(
        responses={("pantry_manager", "confirm_pantry_items"): ToolCallResult(success=True, data=partial)}
    )
    item = {"name": "flour", "quantity": 1, "unit": "bag", "category": "grain"}
    async with running_client(manager) as (client, _manager):
        scan = (
            await client.post("/api/pantry/scan", files={"image": ("s.png", _tiny_png_bytes(), "image/png")})
        ).json()
        result = (
            await client.post("/api/pantry/confirm", json={"scan_id": scan["scan_id"], "items": [item]})
        ).json()
        retry = await client.post(
            "/api/pantry/confirm", json={"scan_id": result["next_scan_id"], "items": [item]}
        )

    assert result["failed_count"] == 1 and result["next_scan_id"] != scan["scan_id"]
    assert retry.status_code == 200, "the fresh ticket lets the user fix and retry only what failed"


async def test_confirm_rejects_a_bad_timezone_before_spending_the_ticket(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_scan(monkeypatch, ["banana"])
    async with running_client() as (client, _manager):
        scan = (
            await client.post("/api/pantry/scan", files={"image": ("s.png", _tiny_png_bytes(), "image/png")})
        ).json()
        bad = await client.post(
            "/api/pantry/confirm", json={"scan_id": scan["scan_id"], "items": [], "timezone": "Mars/Base"}
        )
    assert bad.status_code == 400


async def test_pantry_delete_goes_by_id_and_needs_no_quantity() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "delete_pantry_items"): ToolCallResult(
                success=True,
                data={
                    "outcomes": [{"id": 7, "name": "blueberry", "status": "deleted", "error": None}],
                    "deleted_count": 1,
                    "not_found_count": 0,
                    "failed_count": 0,
                },
            ),
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.delete("/api/pantry/7")

    assert response.status_code == 200
    assert [t for _, t, _ in manager.calls] == ["delete_pantry_items"], "no get_pantry, no remove_items"
    assert next(args for _, t, args in manager.calls if t == "delete_pantry_items") == {"item_ids": [7]}


async def test_pantry_delete_of_a_missing_row_is_a_404() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "delete_pantry_items"): ToolCallResult(
                success=True,
                data={
                    "outcomes": [{"id": 9, "name": None, "status": "not_found", "error": None}],
                    "deleted_count": 0,
                    "not_found_count": 1,
                    "failed_count": 0,
                },
            ),
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.delete("/api/pantry/9")
    assert response.status_code == 404


async def test_pantry_bulk_delete_returns_every_rows_outcome_including_failures() -> None:
    data = {
        "outcomes": [
            {"id": 1, "name": "apple", "status": "deleted", "error": None},
            {"id": 2, "name": None, "status": "not_found", "error": None},
            {"id": 3, "name": None, "status": "failed", "error": "database is locked"},
        ],
        "deleted_count": 1,
        "not_found_count": 1,
        "failed_count": 1,
    }
    manager = FakeManager(
        responses={("pantry_manager", "delete_pantry_items"): ToolCallResult(success=True, data=data)}
    )
    async with running_client(manager) as (client, _manager):
        response = await client.post("/api/pantry/delete", json={"ids": [1, 2, 3]})

    assert response.status_code == 200
    assert response.json() == data, "a partial failure is returned as it happened, never summarised away"


async def test_pantry_edit_sends_only_the_fields_the_client_sent() -> None:
    edited = {"action": "updated", "name": "pork", "item": {"id": 4, "name": "pork"}}
    manager = FakeManager(
        responses={("pantry_manager", "edit_pantry_item"): ToolCallResult(success=True, data=edited)}
    )
    async with running_client(manager) as (client, _manager):
        renamed = await client.patch("/api/pantry/4", json={"name": "pork"})
        cleared = await client.patch("/api/pantry/4", json={"quantity": None})

    assert renamed.status_code == 200 and cleared.status_code == 200
    calls = [args for _, t, args in manager.calls if t == "edit_pantry_item"]
    assert calls[0] == {"item_id": 4, "changes": {"name": "pork"}, "timezone": None}
    # null means "unknown"; leaving a field out means "leave it".
    assert calls[1] == {"item_id": 4, "changes": {"quantity": None}, "timezone": None}


async def test_pantry_edit_conflict_and_validation_map_to_409_and_400() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "edit_pantry_item"): ToolCallResult(
                success=True, data={"error": "conflict", "message": "Change the unit so they match."}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        conflict = await client.patch("/api/pantry/4", json={"name": "pork"})
    assert conflict.status_code == 409
    assert "unit" in conflict.text


async def test_recipes_get_by_id_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("recipe_engine", "get_recipe"): ToolCallResult(success=True, data={"id": "52958", "name": "PBC"})
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/recipes/52958")

    assert response.status_code == 200
    assert response.json()["name"] == "PBC"


async def test_recipes_by_ingredients_proxies_mcp_data_and_is_matched_before_the_id_route() -> None:
    manager = FakeManager(
        responses={
            ("recipe_engine", "get_recipe_by_ingredients"): ToolCallResult(
                success=True, data={"results": [{"id": "1", "match_percentage": 1.0}], "total_matched": 1}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/recipes/by-ingredients", params={"ingredients": ["egg", "flour"]})

    assert response.status_code == 200
    assert response.json()["total_matched"] == 1
    call_args = next(args for _, tool, args in manager.calls if tool == "get_recipe_by_ingredients")
    assert call_args["ingredients"] == ["egg", "flour"]
    # nothing is sent for the bar: each mode applies its own default (0.6 for a list, the matcher's own
    # can_cook for a pantry), which is what lets the pantry button pass mode=cookable without a made-up number
    assert "minimum_match_percentage" not in call_args
    assert call_args["mode"] == "uses_list"


async def test_recipes_by_ingredients_passes_the_cookable_mode_and_an_explicit_bar() -> None:
    manager = FakeManager(
        responses={
            ("recipe_engine", "get_recipe_by_ingredients"): ToolCallResult(
                success=True, data={"results": [], "total_matched": 0}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        await client.get("/api/recipes/by-ingredients", params={"ingredients": ["egg"], "mode": "cookable"})
        await client.get(
            "/api/recipes/by-ingredients",
            params={"ingredients": ["egg"], "mode": "cookable", "minimum_match_percentage": 0.8},
        )
        bad = await client.get("/api/recipes/by-ingredients", params={"ingredients": ["egg"], "mode": "x"})
    first, second = [args for _, tool, args in manager.calls if tool == "get_recipe_by_ingredients"]
    assert first["mode"] == "cookable" and "minimum_match_percentage" not in first
    assert second["minimum_match_percentage"] == 0.8
    assert bad.status_code == 422


async def test_insights_get_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("user_intelligence", "get_taste_insights"): ToolCallResult(
                success=True, data={"time_range": "this_month", "sufficient_history": False}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/insights", params={"time_range": "this_month"})

    assert response.status_code == 200
    assert response.json()["sufficient_history"] is False


async def test_history_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("user_intelligence", "get_meal_history"): ToolCallResult(
                success=True, data={"meals": [], "count": 0}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/history")

    assert response.status_code == 200
    assert response.json() == {"meals": [], "count": 0}


async def test_profile_get_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("user_intelligence", "get_user_profile"): ToolCallResult(
                success=True, data={"household_size": 2}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/profile")

    assert response.status_code == 200
    assert response.json() == {"household_size": 2}


async def test_grocery_list_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "get_grocery_list"): ToolCallResult(
                success=True, data={"id": 1, "sections": []}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/grocery-list")

    assert response.status_code == 200
    assert response.json() == {"id": 1, "sections": []}


async def test_confirming_a_plan_sends_its_list_and_identity_to_the_grocery_tool() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "set_plan_grocery_list"): ToolCallResult(
                success=True, data={"id": 7, "status": "active", "sections": []}
            )
        }
    )
    body = {
        "plan_id": "abc",
        "start_date": "2026-12-14",
        "end_date": "2026-12-18",
        "day_count": 5,
        "recipes": ["Pierogi"],
        "sections": [],
        "checked_names": ["leek"],
        "evaluated_at": "2026-12-14T09:30:00+00:00",
    }
    async with running_client(manager) as (client, _manager):
        response = await client.put("/api/grocery-list/plan", json=body)

    assert response.status_code == 200
    assert response.json()["id"] == 7
    args = next(a for _, tool, a in manager.calls if tool == "set_plan_grocery_list")
    assert args["plan"]["plan_id"] == "abc" and args["plan"]["end_date"] == "2026-12-18"
    assert args["checked_names"] == ["leek"]
    assert args["evaluated_at"] == "2026-12-14T09:30:00+00:00"  # when the sections were worked out travels on


async def test_a_plan_list_with_no_plan_id_is_refused() -> None:
    manager = FakeManager(responses={})
    async with running_client(manager) as (client, _manager):
        response = await client.put(
            "/api/grocery-list/plan",
            json={
                "plan_id": "",
                "start_date": "2026-12-14",
                "end_date": "2026-12-18",
                "day_count": 5,
                "sections": [],
            },
        )
    assert response.status_code == 422


async def test_ticking_an_item_is_saved_through_the_grocery_tool() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "set_grocery_item_checked"): ToolCallResult(
                success=True, data={"id": 7, "sections": []}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.post("/api/grocery-list/7/check", json={"item_name": "leek", "checked": True})

    assert response.status_code == 200
    args = next(a for _, tool, a in manager.calls if tool == "set_grocery_item_checked")
    assert args == {"list_id": 7, "item_name": "leek", "checked": True}


async def test_waste_post_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "log_waste"): ToolCallResult(
                success=True, data={"id": 1, "item_name": "spinach", "insight": None}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.post(
            "/api/waste",
            json={"item_name": "spinach", "quantity_wasted": 1.0, "unit": "bag", "reason": "expired"},
        )

    assert response.status_code == 200
    assert response.json() == {"id": 1, "item_name": "spinach", "insight": None}
    call_args = next(args for _, tool, args in manager.calls if tool == "log_waste")
    assert call_args == {
        "item_name": "spinach",
        "quantity_wasted": 1.0,
        "unit": "bag",
        "reason": "expired",
    }


async def test_waste_get_proxies_mcp_data() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "get_waste_stats"): ToolCallResult(
                success=True, data={"time_range": "this_week", "total_items_wasted": 0}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/waste", params={"time_range": "this_week"})

    assert response.status_code == 200
    assert response.json() == {"time_range": "this_week", "total_items_wasted": 0}


def _meal_plan_manager(recipe_ids: list[tuple[str, str]]) -> FakeManager:
    return FakeManager(
        responses={
            ("pantry_manager", "get_pantry"): ToolCallResult(success=True, data={"items": [], "count": 0}),
            ("pantry_manager", "flag_expiring"): ToolCallResult(success=True, data={"items": [], "count": 0}),
            ("user_intelligence", "get_user_profile"): ToolCallResult(
                success=True, data={"cuisine_preferences": {}}
            ),
            ("recipe_engine", "search_recipes"): ToolCallResult(
                success=True,
                data={
                    "results": [
                        {
                            "id": rid,
                            "name": rid,
                            "cuisine": cuisine,
                            "meal_type": "main",
                            "cook_time_minutes": 30,
                            "dietary_tags": [],
                        }
                        for rid, cuisine in recipe_ids
                    ],
                    "total_matched": len(recipe_ids),
                },
            ),
            ("recipe_engine", "match_ingredients"): ToolCallResult(
                success=True,
                data={
                    "match_score": 0.8,
                    "can_cook": True,
                    "matched_items": [],
                    "substitutable_items": [],
                    "partial_matches": [],
                    "missing_items": [],
                    "critical_missing": [],
                    "summary": "",
                },
            ),
            ("recipe_engine", "get_recipe"): ToolCallResult(
                success=True, data={"servings_base": 2, "ingredients": []}
            ),
            ("recipe_engine", "calculate_nutrition"): ToolCallResult(success=True, data={"calories": 400.0}),
            ("user_intelligence", "check_repetition"): ToolCallResult(
                success=True, data={"repetition_score": 0.0, "recommendation": "acceptable"}
            ),
            ("pantry_manager", "create_grocery_list"): ToolCallResult(
                success=True, data={"id": 1, "status": "active", "sections": []}
            ),
        }
    )


async def test_meal_plan_post_returns_a_real_plan() -> None:
    recipe_ids = [(f"r{i}", f"cuisine{i}") for i in range(5)]
    manager = _meal_plan_manager(recipe_ids)

    async with running_client(manager) as (client, _manager):
        response = await client.post("/api/meal-plan", json={"days": 5, "servings": 2})

    assert response.status_code == 200
    body = response.json()
    assert len(body["days"]) == 5
    assert "grocery_list" in body
    assert "total_distinct_ingredients" in body


async def test_meal_plan_post_a_short_pool_is_a_200_partial_plan_not_an_error() -> None:
    recipe_ids = [("r0", "italian"), ("r1", "mexican")]
    manager = _meal_plan_manager(recipe_ids)

    async with running_client(manager) as (client, _manager):
        response = await client.post("/api/meal-plan", json={"days": 5, "servings": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["plan_status"] == "partial"
    assert [d["state"] for d in body["days"]] == ["planned", "planned", "unfilled", "unfilled", "unfilled"]
    assert "readiness_context" not in body  # an internal hand-off, never sent to the browser
    assert body["readiness"]["cookable_days"] == 2


async def test_meal_plan_post_with_nothing_plannable_is_422_with_the_changes_that_would_help() -> None:
    manager = _meal_plan_manager([("r0", "italian"), ("r1", "mexican"), ("r2", "thai")])
    with_results = manager._responses[("recipe_engine", "search_recipes")]
    call_tool = manager.call_tool

    async def call(
        server: str, tool: str, arguments: dict[str, Any] | None = None, *, required: bool = True
    ) -> ToolCallResult:
        if tool == "search_recipes" and (arguments or {}).get("max_cook_time"):
            return ToolCallResult(success=True, data={"results": [], "total_matched": 0})
        return await call_tool(server, tool, arguments)

    manager.call_tool = call  # type: ignore[method-assign]
    assert with_results.data["results"]  # without a time limit the recipes are there

    async with running_client(manager) as (client, _manager):
        response = await client.post(
            "/api/meal-plan", json={"days": 3, "servings": 2, "max_cook_time_minutes": 1}
        )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "plan_unsatisfiable"
    assert [r["kind"] for r in body["relaxations"]] == ["max_cook_time"]


async def test_meal_plan_post_an_impossible_request_is_422_with_no_suggestions() -> None:
    manager = _meal_plan_manager([])

    async with running_client(manager) as (client, _manager):
        response = await client.post("/api/meal-plan", json={"days": 3, "servings": 2})

    assert response.status_code == 422
    assert response.json()["relaxations"] == []


async def test_meal_plan_post_accepts_the_recipes_earlier_plans_showed() -> None:
    manager = _meal_plan_manager([(f"r{i}", f"cuisine{i}") for i in range(6)])
    shown = [{"recipe_id": "r0", "shown_on": "2026-12-14"}]

    async with running_client(manager) as (client, _manager):
        ok = await client.post("/api/meal-plan", json={"days": 3, "recently_planned": shown})
        bad = await client.post(
            "/api/meal-plan", json={"days": 3, "recently_planned": [{"recipe_id": "r0", "shown_on": "soon"}]}
        )

    assert ok.status_code == 200
    assert bad.status_code in (400, 422)  # a malformed date is refused, not ignored


async def test_waste_get_validation_error_becomes_400() -> None:
    manager = FakeManager(
        responses={
            ("pantry_manager", "get_waste_stats"): ToolCallResult(
                success=True,
                data={"error": "validation_error", "parameter": "time_range", "message": "bad range"},
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/waste", params={"time_range": "bogus"})

    assert response.status_code == 400


# --------------------------------------------------------------------
# cross-cutting: trace id header, error envelope
# --------------------------------------------------------------------


async def test_trace_id_header_present_on_every_response() -> None:
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager) as (client, _manager):
        response = await client.get("/health")

    assert "x-trace-id" in response.headers
    assert len(response.headers["x-trace-id"]) > 0


async def test_error_envelope_shape_is_consistent() -> None:
    manager = FakeManager(
        responses={
            ("recipe_engine", "get_recipe"): ToolCallResult(
                success=True, data={"error": "not_found", "message": "No recipe found.", "recipe_id": "x"}
            )
        }
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/recipes/x")

    assert response.status_code == 404
    body = response.json()
    assert set(body) == {"code", "message", "trace_id"}
    assert body["code"] == "not_found"


async def test_recipe_search_takes_repeated_dietary_filters_and_passes_unenforced_through() -> None:
    body = {
        "results": [{"id": "1", "name": "A"}],
        "total_matched": 1,
        "unenforced_restrictions": ["keto"],
        "excluded_by_ingredient_restrictions": 0,
    }
    manager = FakeManager(
        responses={("recipe_engine", "search_recipes"): ToolCallResult(success=True, data=body)}
    )
    async with running_client(manager) as (client, _manager):
        response = await client.get("/api/recipes/search?dietary_filters=keto&dietary_filters=peanut-free")

    assert response.status_code == 200
    assert response.json()["unenforced_restrictions"] == ["keto"]
    sent = [c for c in manager.calls if c[1] == "search_recipes"][-1][2]
    assert sent["dietary_filters"] == ["keto", "peanut-free"], (
        "list query params must reach the engine as a list"
    )


async def test_livez_is_up_even_when_a_provider_is_down() -> None:
    """The host's restart check must not depend on the model providers (unlike /health, which returns 503)."""
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager, http_status=500) as (client, _manager):
        assert (await client.get("/health")).status_code == 503
        live = await client.get("/livez")
    assert live.status_code == 200
    assert live.json() == {"status": "alive"}


# --------------------------------------------------------------------
# the browser-held profile field on POST /api/recommend
# --------------------------------------------------------------------


async def test_recommend_passes_the_browser_profile_to_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)

    async with running_client() as (client, _manager):
        response = await client.post(
            "/api/recommend",
            data={
                "text": "dinner",
                "profile": '{"dietary_restrictions": ["Veggie"], "favourite_cuisines": ["Indian"]}',
            },
        )
        await asyncio.sleep(0.1)

    assert response.status_code == 202
    assert seen["client_profile"]["dietary_restrictions"] == ["vegetarian"]
    assert seen["client_profile"]["favourite_cuisines"] == ["Indian"]


async def test_recommend_without_a_profile_sends_none(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_run_recommendation(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run_recommendation)

    async with running_client() as (client, _manager):
        await client.post("/api/recommend", data={"text": "dinner", "profile": "{}"})
        await asyncio.sleep(0.1)

    assert seen["client_profile"] is None


async def test_recommend_rejects_a_malformed_or_unknown_profile() -> None:
    async with running_client() as (client, _manager):
        bad_json = await client.post("/api/recommend", data={"text": "dinner", "profile": "{nope"})
        unknown = await client.post(
            "/api/recommend", data={"text": "dinner", "profile": '{"dietary_restrictions": ["fruitarian"]}'}
        )
        ignored_field = await client.post(
            "/api/recommend", data={"text": "dinner", "profile": '{"cooking_skill": "advanced"}'}
        )
    assert bad_json.status_code == unknown.status_code == ignored_field.status_code == 400
    assert bad_json.json()["code"] == "invalid_profile"


async def test_add_item_goes_through_the_checked_confirm_path_with_expiry_and_auto_category() -> None:
    done = {
        "outcomes": [{"name": "yogurt", "stored_name": "yogurt", "status": "added", "quantity_after": 1.0}],
        "added_count": 1,
        "increased_count": 0,
        "replaced_count": 0,
        "failed_count": 0,
    }
    manager = FakeManager(
        responses={("pantry_manager", "confirm_pantry_items"): ToolCallResult(success=True, data=done)}
    )
    async with running_client(manager) as (client, _manager):
        reply = await client.post(
            "/api/pantry/add",
            json={
                "item": {"name": "yogurt", "quantity": 1, "category": "auto", "expiry_date": "2027-01-05"},
                "timezone": "America/New_York",
            },
        )
    assert reply.status_code == 200
    sent = next(args for _, t, args in manager.calls if t == "confirm_pantry_items")
    assert sent["items"][0]["category"] == "auto" and sent["items"][0]["expiry_date"] == "2027-01-05"
    assert sent["timezone"] == "America/New_York"


async def test_add_item_refused_by_the_checks_says_why() -> None:
    refused = {
        "outcomes": [
            {
                "name": "!!!",
                "stored_name": None,
                "status": "failed",
                "error": "That name does not contain an ingredient.",
            }
        ],
        "added_count": 0,
        "increased_count": 0,
        "replaced_count": 0,
        "failed_count": 1,
    }
    manager = FakeManager(
        responses={("pantry_manager", "confirm_pantry_items"): ToolCallResult(success=True, data=refused)}
    )
    async with running_client(manager) as (client, _manager):
        reply = await client.post("/api/pantry/add", json={"item": {"name": "!!!"}})
    assert reply.status_code == 422
    assert reply.json()["code"] == "invalid_item"
    assert "does not contain an ingredient" in reply.json()["message"]


# --------------------------------------------------------------------
# /health: a provider whose key is rejected is not "up"
# --------------------------------------------------------------------


async def test_health_says_a_provider_is_down_when_its_key_is_rejected() -> None:
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager, http_status=401) as (client, _manager):
        response = await client.get("/health")
    body = response.json()
    assert response.status_code == 503
    assert body["providers"]["mistral"]["status"] == "down"
    assert "rejected" in body["providers"]["mistral"]["detail"]
    assert body["providers"]["groq"]["status"] == "down"


async def test_health_says_a_provider_is_down_after_a_real_call_was_refused_with_401() -> None:
    from mealsight.providers import credentials

    credentials.mark_rejected("groq")
    manager = FakeManager(responses={("recipe_engine", "search_recipes"): _search_recipes_ok()})
    async with running_client(manager) as (client, _manager):
        body = (await client.get("/health")).json()
    assert body["providers"]["groq"]["status"] == "down"
    assert "real request" in body["providers"]["groq"]["detail"]
    assert body["providers"]["mistral"]["status"] == "up"


async def test_recommend_says_which_profile_entry_is_too_long_instead_of_cutting_it() -> None:
    long_item = "a" * 61
    async with running_client() as (client, _manager):
        response = await client.post(
            "/api/recommend",
            data={"text": "dinner", "profile": '{"disliked_ingredients": ["' + long_item + '"]}'},
        )
    assert response.status_code == 400 and response.json()["code"] == "invalid_profile"
    assert "60 characters or fewer" in response.json()["message"]
