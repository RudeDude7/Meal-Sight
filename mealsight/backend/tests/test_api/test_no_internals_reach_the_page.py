"""What a person is told when a request is wrong or something breaks: sentences, never the machinery.

The test for each is the same: put the internal word that used to leak into the cause, and check the page's
text does not carry it."""

from __future__ import annotations

import re
from typing import Any

import pytest

from mealsight.api.errors import describe_validation_errors
from tests.test_api.test_app import FakeManager, running_client

# What pydantic, SQLite and Python put in their own messages.
INTERNAL = re.compile(
    r"(\{'|\[\{|'loc'|'type'|'input'|pydantic|errors\.pydantic|Input should|Field required|ValidationError|"
    r"Traceback|sqlite|SQLite|aiosqlite|UNIQUE|IntegrityError|database is locked|Error\b.*:|\.py\b|ctx)"
)


def _clean(text: str) -> None:
    assert not INTERNAL.search(text), text


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/meal-plan", {"days": "many"}),
        ("/api/meal-plan", {"days": 10**9}),
        ("/api/cook", {"recipe_id": "r1", "servings": "x" * 5000}),
        ("/api/grocery-list/items", {"name": "x" * 10_000}),
        ("/api/grocery-list/items", {"name": "salt", "quantity": "lots"}),
        ("/api/waste", {"item_name": "milk", "quantity_wasted": "all"}),
        ("/api/pantry/add", {"item": "not an object"}),
        ("/api/recommend/explore", {}),
    ],
)
async def test_a_wrong_request_is_answered_in_a_sentence_without_the_value_or_the_model(
    path: str, body: dict[str, Any]
) -> None:
    async with running_client() as (client, _manager):
        reply = await client.post(path, json=body)

    assert reply.status_code == 422
    payload = reply.json()
    assert payload["code"] == "validation_error"
    _clean(payload["message"])
    assert len(payload["message"]) < 400, "the value that was sent is not echoed back"


async def test_a_body_that_is_not_json_is_answered_in_a_sentence() -> None:
    async with running_client() as (client, _manager):
        reply = await client.post(
            "/api/meal-plan", content="{not json", headers={"content-type": "application/json"}
        )

    assert reply.status_code == 422
    _clean(reply.json()["message"])
    assert reply.json()["message"] == "The request could not be read."


async def test_a_path_or_query_value_of_the_wrong_kind_names_the_field_in_words() -> None:
    async with running_client() as (client, _manager):
        reply = await client.get("/api/history", params={"days_back": "abc"})

    _clean(reply.json()["message"])
    assert reply.json()["message"] == "days back is not valid."


def test_the_limits_a_field_has_are_said_as_numbers() -> None:
    errors = [
        {"type": "less_than_equal", "loc": ("body", "servings"), "ctx": {"le": 24}, "input": 10**9},
        {"type": "string_too_long", "loc": ("body", "name"), "ctx": {"max_length": 200}, "input": "x" * 9000},
        {"type": "missing", "loc": ("body", "recipe_id"), "input": None},
    ]

    text = describe_validation_errors(errors)

    assert (
        text
        == "servings must be at most 24. name is too long (at most 200 characters). recipe id is required."
    )


def test_more_than_three_problems_say_how_many_more() -> None:
    errors = [{"type": "missing", "loc": ("body", f"f{i}")} for i in range(6)]

    assert describe_validation_errors(errors).endswith("(and 3 more.)")


async def test_a_bad_browser_profile_names_what_is_wrong_without_pydantic_text() -> None:
    async with running_client() as (client, _manager):
        bad_json = await client.post("/api/recommend", data={"text": "dinner", "profile": "{nope"})
        unknown = await client.post(
            "/api/recommend", data={"text": "dinner", "profile": '{"dietary_restrictions": ["fruitarian"]}'}
        )
        wrong_type = await client.post(
            "/api/recommend", data={"text": "dinner", "profile": '{"dietary_restrictions": 7}'}
        )

    for reply in (bad_json, unknown, wrong_type):
        assert reply.status_code == 400 and reply.json()["code"] == "invalid_profile"
        _clean(reply.json()["message"])
    assert bad_json.json()["message"] == "The preferences sent with this request could not be read."


async def test_an_id_too_big_for_the_database_is_refused_not_passed_to_it() -> None:
    manager = FakeManager()
    async with running_client(manager) as (client, _manager):
        reply = await client.delete("/api/pantry/99999999999999999999")

    assert reply.status_code == 422
    _clean(reply.json()["message"])
    assert manager.calls == []


async def test_a_delete_that_fails_inside_the_database_says_so_in_one_plain_sentence() -> None:
    failed = {
        "outcomes": [{"id": 5, "name": None, "status": "failed", "error": "That item could not be deleted."}],
        "deleted_count": 0,
        "not_found_count": 0,
        "failed_count": 1,
    }
    from mealsight.agent.mcp_client import ToolCallResult

    manager = FakeManager(
        responses={("pantry_manager", "delete_pantry_items"): ToolCallResult(success=True, data=failed)}
    )
    async with running_client(manager) as (client, _manager):
        reply = await client.delete("/api/pantry/5")

    assert reply.status_code == 500
    assert reply.json()["message"] == "That item could not be deleted. Try again in a moment."


def test_a_failed_startup_does_not_put_the_exception_on_the_page() -> None:
    from types import SimpleNamespace

    from mealsight.api.dependencies import get_mcp_manager
    from mealsight.api.errors import APIError
    from mealsight.api.startup import McpStartup

    startup = McpStartup(state="failed", attempt=3, last_error="OperationalError: unable to open /srv/x.db")
    request: Any = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(mcp_startup=startup)))

    with pytest.raises(APIError) as caught:
        get_mcp_manager(request)

    assert caught.value.code == "service_failed"
    assert (
        caught.value.message
        == "MealSight could not start its components after 3 attempts. It needs a restart."
    )
    assert startup.snapshot()["last_error"]  # the cause is still on /health for whoever runs the server
