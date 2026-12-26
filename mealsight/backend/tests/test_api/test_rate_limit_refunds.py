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


def test_admitted_refunds_only_an_api_error() -> None:
    limiter = SubmissionRateLimiter(limit=1)
    with pytest.raises(APIError), limiter.admitted("k", too_many="x"):
        raise APIError(400, "invalid_text", "bad")
    with limiter.admitted("k", too_many="x"):  # the refused one cost nothing
        pass
    with pytest.raises(APIError) as caught, limiter.admitted("k", too_many="slow down"):
        pass  # the accepted one did
    assert caught.value.status_code == 429 and caught.value.message == "slow down"


def test_a_crash_after_admission_keeps_the_charge() -> None:
    limiter = SubmissionRateLimiter(limit=1)
    with pytest.raises(RuntimeError), limiter.admitted("k", too_many="x"):
        raise RuntimeError("the run itself failed")
    with pytest.raises(APIError), limiter.admitted("k", too_many="x"):
        pass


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
