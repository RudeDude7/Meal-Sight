"""A simple in-process, per-IP sliding-window rate limiter for POST
/api/recommend specifically — a "submission" starts a real agent run
(several LLM calls, a cascade of MCP tool calls), not a cheap read, so
it gets its own tighter budget than general request traffic.

Deliberately in-process, not backed by Redis or any external store:
this API runs as a single process holding one long-lived
MCPClientManager (mealsight.api.app's own lifespan) — there is no
multi-process/multi-worker deployment to coordinate across yet, so an
in-memory dict is the honest, right-sized choice, not a placeholder for
something more distributed the current deployment doesn't have.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager

from mealsight.api.errors import APIError
from mealsight.config.settings import settings

WINDOW_SECONDS = 60.0


class SubmissionRateLimiter:
    """Sliding window: for a given key (typically a client IP), records a timestamp per ACCEPTED submission
    and refuses once `limit` of them fall within the last WINDOW_SECONDS. Old timestamps are pruned lazily,
    on the next look at that same key: no background sweep needed for an in-process limiter this small. A
    submission the system refuses at validation is refunded (see `admitted`), so only real work counts."""

    def __init__(self, limit: int | None = None, rejected_limit: int | None = None) -> None:
        self._limit = limit if limit is not None else settings.max_submissions_per_minute
        self._rejected_limit = (
            rejected_limit if rejected_limit is not None else settings.max_rejected_submissions_per_minute
        )
        self._submissions: dict[str, list[float]] = defaultdict(list)
        self._rejections: dict[str, list[float]] = defaultdict(list)

    def _recent(self, book: dict[str, list[float]], key: str) -> list[float]:
        cutoff = time.monotonic() - WINDOW_SECONDS
        recent = [t for t in book[key] if t > cutoff]
        book[key] = recent
        return recent

    @contextmanager
    def admitted(
        self,
        key: str,
        *,
        too_many: str,
        too_many_rejected: str = "Too many requests were refused in a minute. Wait a moment and try again.",
    ) -> Iterator[None]:
        """Takes a slot for the work in the `with` block, and gives it back if the request is REFUSED.

        The slot is taken BEFORE the block, so a burst of valid requests cannot all pass the check before any
        is counted (the limit is real). If the block raises APIError (a 4xx: too large, not an image, no
        input) the slot is refunded, because a request the system refused did no work and should not use
        up the quota of a person who mistyped. Any other outcome keeps the charge.

        Refusals are not free either: each one also counts against a separate and much looser budget
        (settings.max_rejected_submissions_per_minute), so a stream of garbage uploads cannot be used to make
        the server read and decode files without limit."""
        if len(self._recent(self._rejections, key)) >= self._rejected_limit:
            raise APIError(429, "rate_limited", too_many_rejected)
        stamp = self.reserve(key)
        if stamp is None:
            raise APIError(429, "rate_limited", too_many)
        try:
            yield
        except APIError:
            self.refund(key, stamp)
            self._rejections[key].append(time.monotonic())
            raise

    def reserve(self, key: str) -> float | None:
        """Takes a slot and returns its timestamp, or None when the key is over its limit. A refused attempt
        takes nothing: it does not extend the lockout."""
        recent = self._recent(self._submissions, key)
        if len(recent) >= self._limit:
            return None
        stamp = time.monotonic()
        recent.append(stamp)
        return stamp

    def refund(self, key: str, stamp: float) -> None:
        """Gives back the slot reserve() returned."""
        recent = self._submissions[key]
        if stamp in recent:
            recent.remove(stamp)

    def reset(self) -> None:
        """Test/diagnostic use only — clears every key's own history."""
        self._submissions.clear()
        self._rejections.clear()
