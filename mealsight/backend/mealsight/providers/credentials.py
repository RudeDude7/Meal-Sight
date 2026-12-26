"""Remembers that a provider rejected its API key, so the next call fails at once.

An authentication failure is not a rate-limit condition and nothing about waiting fixes it. Without this, a
request that needs two calls to the same provider (a photo and a typed message both go to Mistral) sends
the first, is told 401, and then sits behind the provider's 30 s pacing to send the second and be told
401 again: 55 s to say "your key is wrong" twice. After one 401 every call to that provider raises
ProviderAuthError immediately, without queueing and without a request, until the memory expires (the key
is read from the environment, so a fix needs a restart anyway) or a call succeeds.

Only HTTP 401 counts. A 403 can be a Cloudflare block (see providers.groq), which is not a bad key.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from mealsight.providers.exceptions import ProviderAuthError

REJECTION_MEMORY_SECONDS = 300.0

_rejected_at: dict[str, float] = {}
# One event per provider, set while its key is known to be bad. It lets a call that is ALREADY queued behind
# the pacing stop waiting the moment a sibling call learns the key is rejected (a photo and a typed message
# start together).
_events: dict[str, asyncio.Event] = {}


def mark_rejected(provider: str) -> None:
    _rejected_at[provider] = time.monotonic()
    event = _events.get(provider)
    if event is not None:
        event.set()


def clear(provider: str) -> None:
    _rejected_at.pop(provider, None)
    event = _events.get(provider)
    if event is not None:
        event.clear()


def is_rejected(provider: str) -> bool:
    since = _rejected_at.get(provider)
    if since is None:
        return False
    if time.monotonic() - since > REJECTION_MEMORY_SECONDS:
        _rejected_at.pop(provider, None)
        return False
    return True


def reset() -> None:
    """Test-only: forgets every rejection."""
    _rejected_at.clear()
    _events.clear()


def _event(provider: str) -> asyncio.Event:
    event = _events.get(provider)
    if event is None:
        event = asyncio.Event()
        if is_rejected(provider):
            event.set()
        _events[provider] = event
    return event


async def acquire_unless_rejected(
    provider: str, model_id: str, acquire: Callable[[], Awaitable[None]]
) -> None:
    """Queues on the rate limiter, but gives up with ProviderAuthError the moment this provider's key is known
    to be bad, whether that was already so or is learned while waiting. A rejected key is not a rate-limit
    condition."""
    raise_if_rejected(provider, model_id)
    acquiring = asyncio.ensure_future(acquire())
    rejected = asyncio.ensure_future(_event(provider).wait())
    try:
        done, _pending = await asyncio.wait({acquiring, rejected}, return_when=asyncio.FIRST_COMPLETED)
        if acquiring in done:
            acquiring.result()
            return
        raise ProviderAuthError(
            f"{provider} rejected its API key (HTTP 401); not waiting for a rate-limit slot.",
            provider=provider,
            model_id=model_id,
        )
    finally:
        for task in (acquiring, rejected):
            if not task.done():
                task.cancel()
        await asyncio.gather(acquiring, rejected, return_exceptions=True)


def raise_if_rejected(provider: str, model_id: str) -> None:
    """A key already known to be bad must not wait for a slot (and not send a request)."""
    if is_rejected(provider):
        raise ProviderAuthError(
            f"{provider} rejected its API key (HTTP 401); not retrying until it is fixed.",
            provider=provider,
            model_id=model_id,
        )
