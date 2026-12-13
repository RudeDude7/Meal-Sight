"""Guarding the quantity and unit vision reports against text printed on packaging.

A photographed package carries numbers that are not how many of the item are present: "17 servings
per container", "250 calories", "Net wt 12 oz". The prompt tells the model not to read those as a
quantity, and this is the check for when it does anyway. A unit is rejected when it is clearly label
text rather than something you count or measure by: it mentions servings, a per-container or
per-serving figure, calories or nutrition, a percentage, contains a digit, or is more than three
words. The quantity beside such a unit came from the same label, so it is dropped with it, and the
item (which is visibly there, sealed) is recorded as 1 package: that is what the user would count,
and it is the one reading the photo supports. Everything else passes through untouched: "count",
"lb", "bottle", "loaf" and units this list has never heard of are accepted, because a wrong
rejection would erase a real reading.
"""

from __future__ import annotations

import re

_LABEL_TEXT = re.compile(
    r"serving|\bper\b|calorie|\bkcal\b|nutrition|daily value|%|\d|net w|\bweight\b|ingredient",
    re.IGNORECASE,
)
_MAX_UNIT_WORDS = 3
SEALED_PACKAGE_UNIT = "package"


def is_label_text(unit: str) -> bool:
    """True when `unit` reads like packaging text and not like a unit of count or measure."""
    cleaned = unit.strip()
    return bool(_LABEL_TEXT.search(cleaned)) or len(cleaned.split()) > _MAX_UNIT_WORDS


def sanitize_quantity_unit(quantity: float | None, unit: str | None) -> tuple[float | None, str | None]:
    """The (quantity, unit) to store: unchanged unless the unit is label text, in which case 1 package."""
    if unit is not None and is_label_text(unit):
        return 1.0, SEALED_PACKAGE_UNIT
    return quantity, unit
