"""The one moment the whole evaluation runs at, whatever the real time is.

The pipeline reads the time of day to decide the meal type, and the meal type decides which recipes are
searched at all (dinner: main and side only; the afternoon snack window: everything but breakfast). A run that
reads the real clock therefore scores differently at 16:00 and at 18:00, and CI fires at arbitrary times. The
runner sets MEALSIGHT_NOW to PINNED_NOW for every service it starts, so a score is reproducible end to end.

16:00 is the afternoon snack window, the one the Dimension 4 cases were authored in (their
expiring-item recipes are desserts). Behaviour at dinner hours is therefore NOT measured by this suite.
"""

from __future__ import annotations

PINNED_NOW = "2026-12-26T16:00:00"
# What a request at that hour is allowed to see, restated here from the documented behaviour (the snack
# window is everything but breakfast) and not imported from the search code, so the view stays independent.
SNACK_MEAL_TYPES = frozenset({"main", "side", "appetizer", "dessert"})
