"""Which shopping-list lines carry the dislike mark: one matcher, the saved dislikes and the browser's."""

from __future__ import annotations

from mealsight.agent.mcp_client import ToolCallResult
from mealsight.matching.avoid import DISLIKE_NOTE, disliked_names
from tests.test_api.test_app import FakeManager, running_client


def test_the_whole_word_rule_marks_cilantro_and_not_a_look_alike() -> None:
    names = ["red onion", "cilantro", "fresh cilantro leaves", "eggplant", "egg"]
    assert disliked_names(["Cilantro"], names) == ["cilantro", "fresh cilantro leaves"]
    assert disliked_names(["egg"], names) == ["egg"]  # never "eggplant"
    assert disliked_names([], names) == []


async def test_the_endpoint_marks_a_saved_dislike_and_a_browser_one() -> None:
    manager = FakeManager(
        {
            ("user_intelligence", "get_user_profile"): ToolCallResult(
                success=True, data={"disliked_ingredients": ["cilantro"]}
            )
        }
    )
    async with running_client(manager) as (client, _m):
        response = await client.post(
            "/api/profile/dislike-check",
            json={"names": ["cilantro", "olives", "red onion"], "extra": ["olive"]},
        )
    body = response.json()
    assert response.status_code == 200
    assert body["disliked"] == ["cilantro", "olives"] and body["note"] == DISLIKE_NOTE
