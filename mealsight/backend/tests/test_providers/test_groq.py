"""Tests for mealsight.providers.groq, mocked with respx — no live calls."""

from __future__ import annotations

import httpx
import pytest
import respx

from mealsight.config.settings import MODEL_RATE_LIMITS, RateLimitSpec
from mealsight.providers.exceptions import ProviderUnavailable
from mealsight.providers.groq import GroqProvider
from mealsight.providers.rate_limiter import RateLimiter

TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
TEST_MODEL = "test-whisper-model"


@pytest.fixture(autouse=True)
def _register_test_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(MODEL_RATE_LIMITS, TEST_MODEL, RateLimitSpec(rps=1000.0, tpm=0))


@pytest.fixture
def provider() -> GroqProvider:
    client = httpx.AsyncClient()
    return GroqProvider(client, RateLimiter())


@respx.mock
async def test_transcribe_returns_text_on_success(provider: GroqProvider) -> None:
    respx.post(TRANSCRIBE_URL).mock(return_value=httpx.Response(200, json={"text": "chop the onion"}))

    result = await provider.transcribe(b"fake-audio-bytes", "memo.mp3", TEST_MODEL)

    assert result.text == "chop the onion"
    assert result.model_id == TEST_MODEL


@respx.mock
async def test_cloudflare_1010_surfaces_as_provider_unavailable(provider: GroqProvider) -> None:
    cloudflare_body = "<html><body>Sorry, you have been blocked</body></html>\nerror code: 1010"
    respx.post(TRANSCRIBE_URL).mock(
        return_value=httpx.Response(403, text=cloudflare_body, headers={"Content-Type": "text/html"})
    )

    with pytest.raises(ProviderUnavailable) as exc_info:
        await provider.transcribe(b"fake-audio-bytes", "memo.mp3", TEST_MODEL)

    message = str(exc_info.value)
    assert "Cloudflare" in message
    assert "1010" in message
    assert exc_info.value.provider == "groq"


@respx.mock
async def test_request_carries_browser_like_user_agent(provider: GroqProvider) -> None:
    route = respx.post(TRANSCRIBE_URL).mock(return_value=httpx.Response(200, json={"text": "ok"}))

    await provider.transcribe(b"fake-audio-bytes", "memo.mp3", TEST_MODEL)

    sent_headers = route.calls[0].request.headers
    assert "Mozilla" in sent_headers["User-Agent"]


# ---- a rejected key fails fast and is not a rate-limit condition ----


@respx.mock
async def test_a_401_is_a_rejected_key_not_a_generic_outage(provider: GroqProvider) -> None:
    from mealsight.providers.exceptions import ProviderAuthError

    respx.post(TRANSCRIBE_URL).mock(return_value=httpx.Response(401, json={"error": "Invalid API Key"}))

    with pytest.raises(ProviderAuthError):
        await provider.transcribe(b"fake-audio-bytes", "memo.mp3", TEST_MODEL)


@respx.mock
async def test_after_a_401_the_next_call_fails_at_once_without_a_request_or_a_queue(
    provider: GroqProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mealsight.providers.exceptions import ProviderAuthError

    route = respx.post(TRANSCRIBE_URL).mock(
        return_value=httpx.Response(401, json={"error": "Invalid API Key"})
    )
    with pytest.raises(ProviderAuthError):
        await provider.transcribe(b"x", "memo.mp3", TEST_MODEL)
    assert route.call_count == 1

    async def never(*_a: object, **_k: object) -> None:
        raise AssertionError("queued on the rate limiter behind a key already known to be bad")

    monkeypatch.setattr(provider._rate_limiter, "acquire", never)
    with pytest.raises(ProviderAuthError):
        await provider.transcribe(b"x", "memo.mp3", TEST_MODEL)
    assert route.call_count == 1  # no second request was sent


@respx.mock
async def test_a_403_cloudflare_block_is_not_remembered_as_a_bad_key(provider: GroqProvider) -> None:
    from mealsight.providers import credentials

    respx.post(TRANSCRIBE_URL).mock(return_value=httpx.Response(403, text="error code: 1010"))
    with pytest.raises(ProviderUnavailable):
        await provider.transcribe(b"x", "memo.mp3", TEST_MODEL)
    assert credentials.is_rejected("groq") is False


async def test_a_queued_call_stops_waiting_when_a_sibling_learns_the_key_is_bad() -> None:
    import asyncio
    import time

    from mealsight.providers import credentials
    from mealsight.providers.exceptions import ProviderAuthError

    async def a_very_long_queue() -> None:
        await asyncio.sleep(30)  # the provider's 30 s pacing

    started = time.monotonic()
    waiting = asyncio.create_task(credentials.acquire_unless_rejected("mistral", "m", a_very_long_queue))
    await asyncio.sleep(0.05)
    credentials.mark_rejected("mistral")  # the photo call, started at the same time, got its 401
    with pytest.raises(ProviderAuthError):
        await waiting
    assert time.monotonic() - started < 2.0


async def test_a_good_key_still_queues_and_proceeds_normally() -> None:
    from mealsight.providers import credentials

    ran: list[str] = []

    async def acquire() -> None:
        ran.append("acquired")

    await credentials.acquire_unless_rejected("mistral", "m", acquire)
    assert ran == ["acquired"]
