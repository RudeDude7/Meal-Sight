"""An answer to a DIFFERENT question must not pass as "the speaker asked for nothing specific".

Every constraint the extraction model can return is optional, so `{}` and another question's fields used to
validate as a successful extraction and the typed request was silently dropped. The answer now carries one
required field (`request_summary`); without it the answer is refused. A message that WAS read but yielded
nothing is said on the page."""

from __future__ import annotations

import httpx
import pytest

from mealsight.agent.request_audit import request_notes
from mealsight.agent.state import MealSightState
from mealsight.config.settings import settings
from mealsight.perception import processor
from mealsight.perception.models import AudioPerception, ExtractionAnswer, TextPerception, stated_anything
from mealsight.providers import retry
from mealsight.providers.mistral import MistralProvider
from mealsight.providers.rate_limiter import RateLimiter


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def free(self: RateLimiter, *_a: object, **_k: object) -> None:
        return None

    async def no_sleep(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(RateLimiter, "acquire", free)
    monkeypatch.setattr(retry.asyncio, "sleep", no_sleep)


def _answer(content: str) -> httpx.Response:
    return httpx.Response(
        200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 9}}
    )


async def _extract(monkeypatch: pytest.MonkeyPatch, content: str) -> TextPerception:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: _answer(content)))
    provider = MistralProvider(client, RateLimiter())
    monkeypatch.setattr(processor, "get_text_provider", lambda: provider)
    try:
        return await processor.analyze_text_input("two servings, something with lentils, nothing spicy")
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "content",
    ["{}", '{"recipe_id": "r1", "score": 3}', '{"servings": 2}', '{"request_summary": null}', "[]"],
    ids=[
        "empty object",
        "another question's fields",
        "constraints without the marker",
        "null marker",
        "a list",
    ],
)
async def test_an_answer_without_the_marker_is_a_failed_extraction_not_a_request_for_nothing(
    monkeypatch: pytest.MonkeyPatch, content: str
) -> None:
    result = await _extract(monkeypatch, content)

    assert result.failure == "unavailable"
    assert result.servings is None  # and it is not presented as the user's own "defaults"


async def test_an_answer_that_says_nothing_specific_was_asked_is_a_success() -> None:
    answer = ExtractionAnswer(request_summary="")
    assert answer.request_summary == ""


async def test_an_answer_with_the_marker_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    result = await _extract(
        monkeypatch,
        '{"request_summary": "two servings with lentils", "servings": 2, "wanted_foods": ["lentils"]}',
    )

    assert result.failure is None and result.servings == 2 and result.wanted_foods == ["lentils"]


def test_every_kind_of_stated_constraint_counts_as_something_stated() -> None:
    assert not stated_anything(_empty_text())
    for field, value in [
        ("servings", 2),
        ("max_cook_time_minutes", 20),
        ("dietary_restrictions", ["vegan"]),
        ("cuisine_preference", "thai"),
        ("avoid_ingredients", ["nuts"]),
        ("avoid_dishes", ["tacos"]),
        ("mood_or_preference", "light"),
        ("protein_preference", "tofu"),
        ("occasion", "birthday"),
        ("ingredients_on_hand", ["eggs"]),
        ("wanted_foods", ["pierogi"]),
        ("use_up", ["milk"]),
    ]:
        assert stated_anything(_empty_text(**{field: value})), field


def _empty_text(**over: object) -> TextPerception:
    fields: dict[str, object] = {
        "servings": None,
        "max_cook_time_minutes": None,
        "dietary_restrictions": [],
        "cuisine_preference": None,
        "avoid_ingredients": [],
        "avoid_dishes": [],
        "mood_or_preference": None,
        "protein_preference": None,
        "occasion": None,
        "additional_context": None,
    }
    return TextPerception(**{**fields, **over})  # type: ignore[arg-type]


def _state(typed: str, result: TextPerception) -> MealSightState:
    from tests.test_agent.test_nodes import _unified

    return {"text_input": typed, "text_result": result, "unified_request": _unified()}


def _empty_audio(transcript: str) -> AudioPerception:
    return AudioPerception(
        raw_transcript=transcript,
        servings=None,
        max_cook_time_minutes=None,
        dietary_restrictions=[],
        cuisine_preference=None,
        avoid_ingredients=[],
        avoid_dishes=[],
        mood_or_preference=None,
        protein_preference=None,
        occasion=None,
        additional_context=None,
    )


async def test_a_message_that_was_read_but_yielded_nothing_is_said_on_the_page() -> None:
    notes = await request_notes(_state("  something   nice\nfor tonight please  ", _empty_text()))

    assert notes == [
        'Nothing specific could be picked out of "something nice for tonight please", so it did not change '
        "the recommendation."
    ]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        (
            "hello",
            'Nothing specific could be picked out of "hello", so it did not change the recommendation.',
        ),
        (  # the words the user once typed were themselves a sentence: the quote still parses
            "nothing specific could be picked out of it",
            'Nothing specific could be picked out of "nothing specific could be picked out of it", so it did '
            "not change the recommendation.",
        ),
    ],
    ids=["one word", "a sentence about this very notice"],
)
async def test_the_quote_comes_last_so_any_words_the_user_typed_read_correctly(
    typed: str, expected: str
) -> None:
    assert await request_notes(_state(typed, _empty_text())) == [expected]


async def test_a_voice_memo_that_yielded_nothing_is_said_the_same_way() -> None:
    from tests.test_agent.test_nodes import _unified

    state: MealSightState = {"audio_result": _empty_audio("  um, so, yeah  "), "unified_request": _unified()}

    assert await request_notes(state) == [
        'Nothing specific could be picked out of what you said ("um, so, yeah"), so it did not change the '
        "recommendation."
    ]


async def test_nothing_is_said_when_something_was_picked_out_or_the_message_could_not_be_read() -> None:
    assert await request_notes(_state("for two", _empty_text(servings=2))) == []
    # the louder "could not be read" notice covers a failed extraction
    assert await request_notes(_state("for two", _empty_text(failure="unavailable"))) == []


async def test_a_long_message_is_clipped_in_the_note() -> None:
    (note,) = await request_notes(_state("word " * 400, _empty_text()))

    assert len(note) < 300 and "…" in note


def test_the_extraction_prompt_asks_for_the_marker() -> None:
    from mealsight.perception.prompt import build_extraction_prompt

    assert "request_summary: REQUIRED" in build_extraction_prompt("x")
    assert settings is not None
