"""Tests for mealsight.providers.rate_limiter."""

from __future__ import annotations

import asyncio
import time

import pytest

from mealsight.config.settings import MODEL_RATE_LIMITS, RateLimitSpec
from mealsight.providers.rate_limiter import RateLimiter

FAST_MODEL = "test-fast-model"
FAST_RPS = 5.0


@pytest.fixture(autouse=True)
def _register_fast_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(MODEL_RATE_LIMITS, FAST_MODEL, RateLimitSpec(rps=FAST_RPS, tpm=1_000_000))


async def test_token_bucket_blocks_and_releases_at_known_rps() -> None:
    limiter = RateLimiter()
    interval = 1.0 / FAST_RPS

    started = time.monotonic()
    for _ in range(3):
        await limiter.acquire(FAST_MODEL, estimated_tokens=1)
    elapsed = time.monotonic() - started

    # First call is free (bucket starts full); the next two each cost one
    # interval's wait, so three calls take roughly 2 intervals, not 0.
    assert elapsed >= interval * 1.5
    assert elapsed < interval * 4


async def test_concurrent_acquires_serialize() -> None:
    limiter = RateLimiter()
    interval = 1.0 / FAST_RPS

    started = time.monotonic()
    await asyncio.gather(*(limiter.acquire(FAST_MODEL, estimated_tokens=1) for _ in range(3)))
    elapsed = time.monotonic() - started

    # If concurrent callers didn't serialize against the same bucket, all
    # three would return almost immediately instead of paying for two
    # intervals' worth of waiting between them.
    assert elapsed >= interval * 1.5


async def test_reconcile_gives_back_overestimated_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(MODEL_RATE_LIMITS, "test-token-model", RateLimitSpec(rps=1000.0, tpm=100))
    limiter = RateLimiter()
    await limiter.acquire("test-token-model", estimated_tokens=100)

    token_bucket = limiter._buckets_for("test-token-model")[1]
    assert token_bucket is not None
    assert token_bucket.tokens == pytest.approx(0.0)

    await limiter.reconcile("test-token-model", actual_tokens=50, estimated_tokens=100)

    assert token_bucket.tokens == pytest.approx(50.0)


async def test_reconcile_takes_back_underestimated_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(MODEL_RATE_LIMITS, "test-token-model-2", RateLimitSpec(rps=1000.0, tpm=100))
    limiter = RateLimiter()
    await limiter.acquire("test-token-model-2", estimated_tokens=50)

    token_bucket = limiter._buckets_for("test-token-model-2")[1]
    assert token_bucket is not None
    assert token_bucket.tokens == pytest.approx(50.0)

    await limiter.reconcile("test-token-model-2", actual_tokens=90, estimated_tokens=50)

    assert token_bucket.tokens == pytest.approx(10.0)


async def test_model_with_zero_tpm_has_no_token_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(MODEL_RATE_LIMITS, "test-no-tpm-model", RateLimitSpec(rps=1000.0, tpm=0))
    limiter = RateLimiter()

    # Should not hang waiting on a token bucket that can never have room.
    await asyncio.wait_for(limiter.acquire("test-no-tpm-model", estimated_tokens=999_999), timeout=1.0)

    request_bucket, token_bucket = limiter._buckets_for("test-no-tpm-model")
    assert token_bucket is None


# ---- a measured burst is a sliding window: "2 in any 60 seconds", not "one every 30" -----------------

MIN = "ministral-8b-2512"  # window_requests=2: measured against the provider (2026-12-30)


class _Clock:
    """Time that only moves when something sleeps, so a minute of limiter behaviour runs in no time."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    from types import SimpleNamespace

    from mealsight.providers import rate_limiter as module

    fake = _Clock()
    monkeypatch.setattr(module, "time", fake)
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(Lock=asyncio.Lock, sleep=fake.sleep))
    return fake


async def test_the_first_two_requests_a_minute_go_at_once_and_the_third_waits_for_the_oldest(
    clock: _Clock,
) -> None:
    from mealsight.providers.rate_limiter import WINDOW_SAFETY_SECONDS, WINDOW_SECONDS

    limiter = RateLimiter()
    start = clock.now
    await limiter.acquire(MIN, 100)
    await limiter.acquire(MIN, 100)
    assert clock.now == start  # a lone text request (two calls) is not made to wait
    first = limiter.last_wait(MIN)
    assert first is not None and first.wait_seconds == 0

    await limiter.acquire(MIN, 100)

    waited = limiter.last_wait(MIN)
    assert waited is not None and waited.binding_bucket == "rps"
    assert waited.wait_seconds == WINDOW_SECONDS + WINDOW_SAFETY_SECONDS
    assert clock.now == start + WINDOW_SECONDS + WINDOW_SAFETY_SECONDS  # it really waited what it said


async def test_the_wait_is_measured_from_the_oldest_request_so_a_countdown_never_overstates_it(
    clock: _Clock,
) -> None:
    limiter = RateLimiter()
    await limiter.acquire(MIN, 100)  # t = 0
    clock.now += 57
    await limiter.acquire(MIN, 100)  # t = 57: still room for it (2 in the window)
    clock.now += 1  # t = 58

    before = clock.now
    await limiter.acquire(MIN, 100)

    info = limiter.last_wait(MIN)
    assert info is not None and info.wait_seconds == pytest.approx(
        61 - 58
    )  # the first leaves at 61, not 30 on
    assert clock.now - before == pytest.approx(
        info.wait_seconds
    )  # and the wait it announced is the wait it did


async def test_a_request_after_a_quiet_minute_is_not_made_to_wait(clock: _Clock) -> None:
    limiter = RateLimiter()
    await limiter.acquire(MIN, 100)
    await limiter.acquire(MIN, 100)
    clock.now += 120

    await limiter.acquire(MIN, 100)
    await limiter.acquire(MIN, 100)

    info = limiter.last_wait(MIN)
    assert info is not None and info.wait_seconds == 0


@pytest.mark.parametrize("seed", range(1, 9))
async def test_the_provider_is_never_sent_more_than_two_requests_in_any_minute(
    clock: _Clock, seed: int
) -> None:
    import random

    rng = random.Random(seed)
    limiter = RateLimiter()
    sent: list[float] = []
    for _ in range(40):
        clock.now += rng.choice([0, 0, 0.5, 3, 12, 29, 31, 45, 60, 75])
        await limiter.acquire(MIN, rng.choice([100, 1000, 6000]))
        sent.append(clock.now)  # the moment the request would be sent

    for i, moment in enumerate(sent):
        in_window = [t for t in sent if moment <= t < moment + 60.0]
        assert len(in_window) <= 2, f"{len(in_window)} requests in the minute starting at call {i}"
    assert max(b - a for a, b in zip(sent, sent[1:], strict=False)) <= 75 + 61  # and it never stalls for long


async def test_a_model_with_no_measured_burst_is_still_spaced_one_interval_apart(clock: _Clock) -> None:
    limiter = RateLimiter()
    start = clock.now
    for _ in range(3):
        await limiter.acquire(FAST_MODEL, 1)

    assert clock.now - start == pytest.approx(2 / FAST_RPS)  # the old token bucket, untouched


async def test_a_photo_call_on_the_vision_model_does_not_wait_for_the_reasoning_models_window() -> None:
    """Per-model bucketing under concurrency, not only in a header: with the 8b's two slots a minute spent
    (extraction and reasoning), a vision call on ministral-14b-2512 is granted at once, while a third 8b call
    would have to wait most of a minute. This is what turns a photo recommendation from three calls in one
    bucket into two and one."""
    limiter = RateLimiter()
    eight, fourteen = "ministral-8b-2512", "ministral-14b-2512"
    await limiter.acquire(eight, estimated_tokens=1000)
    await limiter.acquire(eight, estimated_tokens=1000)
    window = limiter._window_for(eight)
    assert window is not None and window.time_until_available() > 30  # a third 8b call would wait

    started = time.monotonic()
    await asyncio.wait_for(limiter.acquire(fourteen, estimated_tokens=4000), timeout=1.0)
    assert time.monotonic() - started < 0.5
