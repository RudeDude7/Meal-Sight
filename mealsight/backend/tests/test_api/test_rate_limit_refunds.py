# ruff: noqa: E501  (long request lines)
"""A request the system refuses at validation does not use up the quota of the person who made it.

Found 2026-12-26: the limiter ran BEFORE validation, so about ten refused uploads in a minute (an oversized photo
tried three or four times, a wrong file type) made every request return 429, valid ones included. The slot is now
taken first (so a burst of valid requests is genuinely limited) and refunded when the request is refused.
"""

from __future__ import annotations

from typing import Any

import pytest

from mealsight.api import routers
from mealsight.api.errors import APIError
from mealsight.api.rate_limit import SubmissionRateLimiter
from tests.test_api.test_app import running_client

recommend_module = routers.recommend

TOO_LONG = "x" * 2001  # over the 2000-character text limit: refused at validation


@pytest.fixture(autouse=True)
def _no_real_run(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_run(**_kwargs: Any) -> dict[str, Any]:
        return {"final_response": "ok", "stream_messages": []}

    monkeypatch.setattr(recommend_module, "run_recommendation", fake_run)


async def test_ten_refused_submissions_then_a_valid_one_succeeds() -> None:
    async with running_client(rate_limit=10) as (client, _m):
        refused = [await client.post("/api/recommend", data={"text": TOO_LONG}) for _ in range(10)]
        valid = await client.post("/api/recommend", data={"text": "a quick dinner"})
    assert {r.status_code for r in refused} == {400}
    assert valid.status_code == 202, valid.text


async def test_refused_submissions_of_every_kind_are_free() -> None:
    async with running_client(rate_limit=2) as (client, _m):
        for _ in range(4):
            assert (await client.post("/api/recommend", data={"text": TOO_LONG})).status_code == 400
            assert (await client.post("/api/recommend", data={})).status_code == 400  # nothing sent
            bad = await client.post(
                "/api/recommend", files={"image": ("a.jpg", b"not an image", "image/jpeg")}
            )
            assert bad.status_code == 400
        first = await client.post("/api/recommend", data={"text": "one"})
        second = await client.post("/api/recommend", data={"text": "two"})
    assert first.status_code == second.status_code == 202


async def test_a_flood_of_valid_submissions_is_still_limited() -> None:
    async with running_client(rate_limit=10) as (client, _m):
        codes = [
            (await client.post("/api/recommend", data={"text": f"request {i}"})).status_code
            for i in range(13)
        ]
    assert codes[:10] == [202] * 10
    assert codes[10:] == [429] * 3


async def test_refused_and_valid_submissions_are_counted_separately() -> None:
    async with running_client(rate_limit=3) as (client, _m):
        for _ in range(6):
            await client.post("/api/recommend", data={"text": TOO_LONG})
        codes = [
            (await client.post("/api/recommend", data={"text": f"ok {i}"})).status_code for i in range(4)
        ]
    assert codes == [202, 202, 202, 429]


async def test_a_stream_of_refused_uploads_is_still_throttled_by_its_own_looser_cap() -> None:
    async with running_client(rate_limit=10) as (client, _m):
        codes = [
            (await client.post("/api/recommend", data={"text": TOO_LONG})).status_code for _ in range(62)
        ]
        after = await client.post("/api/recommend", data={"text": "a valid one"})
    assert codes[:60] == [400] * 60
    assert codes[60:] == [429, 429]
    assert after.status_code == 429  # garbage cannot be streamed forever


@pytest.mark.parametrize(
    "failure",
    [
        APIError(400, "invalid_text", "bad"),
        RuntimeError("the system's own fault"),
        ValueError("a library error"),
    ],
    ids=["the person's mistake (4xx)", "the system's own failure", "a library error"],
)
def test_a_request_that_does_not_get_through_checking_gives_its_slot_back(failure: Exception) -> None:
    limiter = SubmissionRateLimiter(limit=1)
    with pytest.raises(type(failure)), limiter.admitted("k", too_many="x"):
        raise failure
    with limiter.admitted("k", too_many="x"):  # the one that failed cost nothing
        pass
    with pytest.raises(APIError) as caught, limiter.admitted("k", too_many="slow down."):
        pass  # the one that went through did
    assert caught.value.status_code == 429 and caught.value.message.startswith("slow down. Try again in ")


def test_a_caller_that_goes_away_while_being_checked_gives_its_slot_back_and_is_not_a_refusal() -> None:
    import asyncio

    limiter = SubmissionRateLimiter(limit=1, rejected_limit=1)
    with pytest.raises(asyncio.CancelledError), limiter.admitted("k", too_many="x"):
        raise asyncio.CancelledError
    for _ in range(3):  # not counted against the refusals budget (limit 1) either
        with limiter.admitted("k", too_many="x"):
            limiter.refund("k", limiter._submissions["k"][-1])


class _Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def monotonic(self) -> float:
        return self.now


def test_the_429_names_the_wait_and_it_is_the_real_one(monkeypatch: pytest.MonkeyPatch) -> None:
    from mealsight.api import rate_limit

    clock = _Clock(1000.0)
    monkeypatch.setattr(rate_limit, "time", clock)
    limiter = SubmissionRateLimiter(limit=2)
    with limiter.admitted("k", too_many="Too many."):
        pass
    clock.now = 1020.0
    with limiter.admitted("k", too_many="Too many."):
        pass

    clock.now = 1030.5  # the first slot (taken at 1000) frees at 1060: 29.5 s away, said as 30
    with pytest.raises(APIError) as caught, limiter.admitted("k", too_many="Too many."):
        pass
    assert caught.value.message == "Too many. Try again in 30 seconds."
    assert caught.value.headers == {"Retry-After": "30"}
    assert caught.value.details == {"retry_after_seconds": 30}

    clock.now = 1059.5  # half a second left is still said as 1 second, never 0
    with pytest.raises(APIError) as soon, limiter.admitted("k", too_many="Too many."):
        pass
    assert soon.value.message == "Too many. Try again in 1 second."

    clock.now = 1060.1  # and at that moment the slot really is free
    with limiter.admitted("k", too_many="Too many."):
        pass


def test_the_refusals_budget_names_its_wait_too(monkeypatch: pytest.MonkeyPatch) -> None:
    from mealsight.api import rate_limit

    clock = _Clock(500.0)
    monkeypatch.setattr(rate_limit, "time", clock)
    limiter = SubmissionRateLimiter(limit=10, rejected_limit=1)
    with pytest.raises(APIError), limiter.admitted("k", too_many="x"):
        raise APIError(400, "bad", "bad")
    clock.now = 510.0

    with pytest.raises(APIError) as caught, limiter.admitted("k", too_many="x", too_many_rejected="Slow."):
        pass

    assert caught.value.message == "Slow. Try again in 50 seconds."


async def test_the_http_429_carries_a_retry_after_header_and_the_same_number_in_its_words() -> None:
    async with running_client(rate_limit=1) as (client, _m):
        await client.post("/api/recommend", data={"text": "one"})
        limited = await client.post("/api/recommend", data={"text": "two"})

    assert limited.status_code == 429
    wait = int(limited.headers["retry-after"])
    assert 1 <= wait <= 60
    assert limited.json()["message"].endswith(f"Try again in {wait} second{'s' if wait != 1 else ''}.")
    assert limited.json()["retry_after_seconds"] == wait


async def test_a_failure_of_the_systems_own_while_checking_a_photo_costs_no_slot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(_image: bytes) -> None:
        raise RuntimeError("the image library failed")

    monkeypatch.setattr(recommend_module, "validate_image", explode)
    from mealsight.api.routers import pantry as pantry_router

    async with running_client(rate_limit=1) as (client, _m):
        for _ in range(4):
            # the test client re-raises what the server turns into a 500
            with pytest.raises(RuntimeError, match="image library"):
                await client.post("/api/recommend", files={"image": ("a.jpg", b"x" * 500, "image/jpeg")})
        monkeypatch.undo()
        monkeypatch.setattr(recommend_module, "run_recommendation", lambda **_k: None)
        ok = await client.post("/api/recommend", data={"text": "a valid one"})
    assert ok.status_code == 202, ok.text
    assert pantry_router is not None


def test_being_refused_by_the_limit_does_not_extend_the_lockout() -> None:
    limiter = SubmissionRateLimiter(limit=1)
    stamp = limiter.reserve("k")
    assert stamp is not None
    assert limiter.reserve("k") is None and limiter.reserve("k") is None
    limiter.refund("k", stamp)
    assert limiter.reserve("k") is not None  # the refused attempts above did not occupy slots


async def test_a_refused_photo_scan_gives_its_slot_back() -> None:
    async with running_client(rate_limit=2) as (client, _m):
        for _ in range(5):
            bad = await client.post(
                "/api/pantry/scan", files={"image": ("a.jpg", b"not an image", "image/jpeg")}
            )
            assert bad.status_code == 400
        # still has its full quota: the limiter is shared with /api/recommend
        ok = [await client.post("/api/recommend", data={"text": f"ok {i}"}) for i in range(2)]
    assert [r.status_code for r in ok] == [202, 202]
