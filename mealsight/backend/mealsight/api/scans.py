"""ScanStore: the single-use tickets that tie a grocery-capture confirmation to the photo scan it came
from.

A scan issues a ticket (scan_id); confirming the scan spends it. A ticket cannot be spent twice, so
pressing Confirm twice, or replaying a request, cannot add the same groceries to the pantry twice.
That is the double-counting the Home path suffers when the same fridge is photographed again: a
photo is a fresh observation, but one proposal is one purchase. In-memory and process-local, like
SessionStore (one worker).
"""

from __future__ import annotations

import time
import uuid

DEFAULT_TTL_SECONDS = 60 * 60
MAX_TICKETS = 500


class ScanStore:
    def __init__(self, ttl_seconds: float = DEFAULT_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._open: dict[str, float] = {}

    def issue(self) -> str:
        self._sweep()
        if len(self._open) >= MAX_TICKETS:  # drop the oldest rather than refuse a new scan
            oldest = min(self._open, key=lambda key: self._open[key])
            del self._open[oldest]
        scan_id = str(uuid.uuid4())
        self._open[scan_id] = time.monotonic() + self._ttl
        return scan_id

    def spend(self, scan_id: str) -> bool:
        """True exactly once per issued, unexpired ticket."""
        self._sweep()
        return self._open.pop(scan_id, None) is not None

    def _sweep(self) -> None:
        now = time.monotonic()
        for key in [k for k, expires in self._open.items() if expires <= now]:
            del self._open[key]
