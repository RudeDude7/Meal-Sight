"""The one moment a pinned run treats as "now".

Unset in normal use. The evaluation sets MEALSIGHT_NOW (an ISO time such as 2026-12-26T16:00:00) for every
service it starts, so that nothing in a run depends on when it happens to be started: the meal type, which
decides what is searched (mealsight.user_intelligence.context), and the calendar date pantry freshness is
counted from (mealsight.pantry.expiry.today_in). A malformed value is ignored and the real clock is used, the
safe fallback.
"""

from __future__ import annotations

import os
from datetime import datetime

NOW_OVERRIDE_ENV = "MEALSIGHT_NOW"


def pinned_now() -> datetime | None:
    """The pinned moment, or None when no valid pin is set."""
    pinned = os.environ.get(NOW_OVERRIDE_ENV)
    if not pinned:
        return None
    try:
        return datetime.fromisoformat(pinned)
    except ValueError:
        return None
