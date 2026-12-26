"""In-memory session store backing POST /api/recommend's 202-Accepted,
poll-for-status pattern: one RecommendationSession per session_id,
mutated in place as the background agent run progresses from pending
through running to complete or failed.

In-memory, not persisted: matches the single-process, single
long-lived-MCPClientManager design of mealsight.api.app's own lifespan
(mealsight.api.rate_limit's own docstring makes the identical point for
the same reason) — a restart loses in-flight sessions, which is an
acceptable, honest trade-off for the current deployment shape, not
something silently glossed over.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from mealsight.api.streaming import SessionStream

SessionStatus = Literal["pending", "running", "complete", "failed"]


@dataclass
class RecommendationSession:
    session_id: str
    stream: SessionStream
    status: SessionStatus = "pending"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    trace_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    error_code: str = "run_failed"


class SessionStore:
    """Every method here is synchronous and non-blocking (plain dict
    reads/writes) — safe to call from the request handler and the
    background task without a lock, since asyncio only switches tasks
    at an `await`, and nothing here awaits."""

    def __init__(self) -> None:
        self._sessions: dict[str, RecommendationSession] = {}

    def create(self) -> RecommendationSession:
        session_id = str(uuid.uuid4())
        session = RecommendationSession(session_id=session_id, stream=SessionStream(session_id))
        self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> RecommendationSession | None:
        return self._sessions.get(session_id)

    def active_count(self) -> int:
        """Runs that have been accepted and have not finished. They all share one provider rate limit, so
        a new run waits behind these (surfaced by GET /health so the UI can say so)."""
        return sum(1 for s in self._sessions.values() if s.status in ("pending", "running"))

    def mark_running(self, session_id: str, trace_id: str) -> None:
        session = self._sessions[session_id]
        session.status = "running"
        session.trace_id = trace_id

    def mark_complete(self, session_id: str, result: dict[str, Any]) -> None:
        session = self._sessions[session_id]
        session.status = "complete"
        session.result = result

    def mark_failed(self, session_id: str, error: str, code: str = "run_failed") -> None:
        session = self._sessions[session_id]
        session.status = "failed"
        session.error = error
        session.error_code = code

    def sweep_expired(self, ttl_seconds: float) -> int:
        """Deletes every session whose created_at is older than
        ttl_seconds — the "clean up session state after a timeout" this
        phase's own task named directly. Returns how many were removed,
        purely for logging; called periodically from mealsight.api.
        app's own lifespan, never from a request handler."""
        now = datetime.now(UTC)
        expired = [
            session_id
            for session_id, session in self._sessions.items()
            if (now - session.created_at).total_seconds() > ttl_seconds
        ]
        for session_id in expired:
            del self._sessions[session_id]
        return len(expired)
