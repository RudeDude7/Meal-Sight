"""A count of things as a person says it: 4 3/4 tomatoes, 1/4 of one.

Eighths, the same fractions a recipe uses."""

from __future__ import annotations

from fractions import Fraction

# Within this of an eighth, the eighth is what the number is (4.7501 is 4 3/4). Further off it is not an
# eighth, and is shown as the decimal it is, never rounded into a fraction it is not.
_NEAR_EIGHTH = 1 / 64


def count_text(value: float) -> str:
    """ "4 3/4", "1/4", "2", or a two decimal figure when the value is not close to an eighth."""
    eighths = round(value * 8)
    if abs(value - eighths / 8) > _NEAR_EIGHTH:
        return f"{value:.2f}".rstrip("0").rstrip(".")
    whole, remainder = divmod(eighths, 8)
    if remainder == 0:
        return str(whole)
    part = Fraction(remainder, 8)
    text = f"{part.numerator}/{part.denominator}"
    return text if whole == 0 else f"{whole} {text}"
