# ruff: noqa: E501  (long request lines)
"""User-facing wording the tester found misleading (2026-12-26).

* a 0-byte upload said "Provide at least one of image, audio, or text" (something WAS provided; it was empty);
* "17.9MB over the 10MB limit" divided by 1,048,576 and printed "MB" (a file Finder calls 18.8 MB);
* the no-cookable text printed "(ingredient match 0.0)", internal scoring vocabulary.
"""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.agent.nodes.reason import _no_cookable_explanation
from mealsight.api import routers
from mealsight.perception.validation import (
    BYTES_PER_MB,
    AudioValidationError,
    ImageValidationError,
    validate_audio,
    validate_image,
)
from tests.test_api.test_app import running_client

recommend_module = routers.recommend


@pytest.fixture(autouse=True)
def _no_real_run(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run(**_kwargs: Any) -> dict[str, Any]:
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run)


async def test_a_zero_byte_photo_says_it_is_empty_not_that_nothing_was_provided() -> None:
    async with running_client() as (client, _m):
        response = await client.post("/api/recommend", files={"image": ("empty.jpg", b"", "image/jpeg")})
    body = response.json()
    assert response.status_code == 400 and body["code"] == "empty_image"
    assert "empty (0 bytes)" in body["message"] and "photo" in body["message"]


async def test_a_zero_byte_voice_memo_says_it_is_empty() -> None:
    async with running_client() as (client, _m):
        response = await client.post("/api/recommend", files={"audio": ("empty.wav", b"", "audio/wav")})
    body = response.json()
    assert (
        response.status_code == 400 and body["code"] == "empty_audio" and "empty (0 bytes)" in body["message"]
    )


async def test_sending_nothing_at_all_is_still_no_input_provided() -> None:
    async with running_client() as (client, _m):
        response = await client.post("/api/recommend", data={})
    assert response.json()["code"] == "no_input_provided"


async def test_a_zero_byte_scan_photo_says_it_is_empty() -> None:
    async with running_client() as (client, _m):
        response = await client.post("/api/pantry/scan", files={"image": ("empty.jpg", b"", "image/jpeg")})
    assert response.status_code == 400 and response.json()["code"] == "empty_image"


def test_a_megabyte_is_a_million_bytes_and_the_message_says_so() -> None:
    assert BYTES_PER_MB == 1_000_000
    # What Finder shows as 18.8 MB (18,800,000 bytes) was reported as "17.9MB" against a "10MB" limit.
    with pytest.raises(ImageValidationError) as caught:
        validate_image(b"\x00" * 18_800_000)
    assert str(caught.value) == "Image is 18.8MB, over the 10MB limit."


def test_the_limit_is_exactly_ten_million_bytes() -> None:
    with pytest.raises(ImageValidationError) as over:
        validate_image(b"\x00" * 10_000_001)
    assert "over the 10MB limit" in str(over.value)
    with pytest.raises(
        ImageValidationError
    ) as at:  # at the limit the SIZE check passes; the bytes are not an image
        validate_image(b"\x00" * 10_000_000)
    assert "over" not in str(at.value)


def test_the_audio_message_uses_the_same_units() -> None:
    with pytest.raises(AudioValidationError) as caught:
        validate_audio(b"\x00" * 26_000_000)
    assert str(caught.value) == "Audio is 26.0MB, over the 25MB limit."


def test_the_no_cookable_text_is_in_words_a_user_would_use() -> None:
    explanation = _no_cookable_explanation(
        [
            {
                "name": "Baingan Bharta",
                "match_score": 0.0,
                "missing_items": [{"name": "eggplant"}, {"name": "onion"}],
            }
        ]
    )["explanation"]
    assert "Baingan Bharta, but it needs eggplant, onion" in explanation
    assert "match" not in explanation.lower().replace("matches", "") and "0.0" not in explanation
