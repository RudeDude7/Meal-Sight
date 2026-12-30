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

import asyncio
import math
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
        too_many_rejected: str = "Too many requests were refused in a minute.",
    ) -> Iterator[None]:
        """Takes a slot for the work in the `with` block; gives it back if the request does not get through.

        The slot is taken BEFORE the block, so a burst of valid requests cannot all pass the check before any
        is counted (the limit is real). The block is the checking of what was sent: if it raises ANYTHING (a
        4xx the person caused: too large, not an image, no input; or a failure of the system's own while
        checking it) the slot is refunded, because a request that never became work should not use up the
        quota of a person who mistyped or hit a fault that was not theirs. A request that passes keeps the
        charge. A refused wait says how long: every limit message ends "Try again in N seconds." and carries
        a Retry-After header.

        Refusals are not free either: each one also counts against a separate and much looser budget
        (settings.max_rejected_submissions_per_minute), so a stream of garbage uploads cannot be used to make
        the server read and decode files without limit."""
        if len(self._recent(self._rejections, key)) >= self._rejected_limit:
            raise self._limited(too_many_rejected, self._rejections, key, self._rejected_limit)
        stamp = self.reserve(key)
        if stamp is None:
            raise self._limited(too_many, self._submissions, key, self._limit)
        try:
            yield
        except asyncio.CancelledError:
            self.refund(key, stamp)  # the caller went away: no work was done, and it is not a refusal either
            raise
        except Exception:
            self.refund(key, stamp)
            self._rejections[key].append(time.monotonic())
            raise

    def _limited(self, message: str, book: dict[str, list[float]], key: str, limit: int) -> APIError:
        """The 429, saying when a slot frees: the oldest of the `limit` counted entries leaves the window
        WINDOW_SECONDS after it was made. Rounded UP, so "in 12 seconds" is never a second too early."""
        recent = sorted(self._recent(book, key))
        counted = recent[-limit:] if limit > 0 and len(recent) >= limit else recent
        frees_at = (counted[0] if counted else time.monotonic()) + WINDOW_SECONDS
        wait = max(1, math.ceil(frees_at - time.monotonic()))
        return APIError(
            429,
            "rate_limited",
            f"{message} Try again in {wait} second{'s' if wait != 1 else ''}.",
            headers={"Retry-After": str(wait)},
            details={"retry_after_seconds": wait},
        )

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
