"""What one recipe line weighs, and how sure that is: one definition for nutrition, the cook and the check.

THREE KINDS OF ANSWER
  measured  the recipe says a weight (g, kg, oz, lb): exact as far as the recipe is.
  density   a volume of something whose density is held (mealsight.pantry.density: USDA household measures
            and the King Arthur chart; and the measures in reference_weights marked exact): a few percent.
  typical   a count ("1 onion", "2 eggs") or a volume that depends on cutting and packing ("1 cup chopped
            onion"), read from USDA's food portions (mealsight.pantry.reference_weights). A different onion
            weighs a different amount, so this is an ESTIMATE and is labelled one wherever it is shown.
Anything else (a volume with no density, a count with no portion, a unit nobody can weigh) has no weight:
it is left out of a nutrition total, and a deduction says so. There is no flat 240 g a cup any more: that
was water, and it made a cup of flour twice as heavy as it is and parsley as heavy as stock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.amounts import VOLUME_ML, to_package_amount
from mealsight.pantry.density import DENSITY_G_PER_ML
from mealsight.pantry.reference_weights import REFERENCE_WEIGHTS, ReferenceWeight
from mealsight.pantry.volume_weights import VOLUME_WEIGHTS
from mealsight.units import COUNT_WORDS, canonical_unit

_SIZE_WORDS = re.compile(r"\b(extra large|jumbo|large|medium|small)\b")

# The generated chart is keyed by the chart's own wording ("unsalted butter", "extra virgin olive oil"); a
# line is looked up under its matching key ("butter", "olive oil"), so the chart is keyed the same way.
_VOLUME_BY_KEY = {normalize_ingredient(name): row for name, row in VOLUME_WEIGHTS.items()}


@dataclass(frozen=True)
class LineWeight:
    grams: float
    # True when the figure is a typical size, not a measurement or a density.
    typical: bool
    # How it was worked out, in words: the USDA portion it came from, or the measure the recipe gave.
    basis: str


def _has(words: tuple[str, ...], text: str) -> bool:
    return any(re.search(rf"\b{re.escape(w)}s?\b", text) for w in words)


def _allowed(ref: ReferenceWeight, text: str) -> bool:
    if ref.block and _has(ref.block, text):
        return False
    return not ref.require or _has(ref.require, text)


def line_weight(
    quantity: float | None, unit: str | None, canonical: str, *, text: str = ""
) -> LineWeight | None:
    """The weight of `quantity` `unit` of this ingredient, or None when nothing sourced says. `text` is the
    line as written (its name and its measure), used only to tell "1 large onion" from "1 small onion" and to
    refuse a reading that does not fit ("4 lime leaves" is not 4 limes)."""
    if quantity is None:
        return None
    written = text.lower()
    word = canonical_unit(unit)
    in_base = to_package_amount(quantity, unit)
    if in_base is not None and in_base[1] == "g":
        return LineWeight(in_base[0], False, f"{quantity:g} {unit} as written")

    ref = REFERENCE_WEIGHTS.get(canonical)
    if in_base is not None:  # a volume
        density = DENSITY_G_PER_ML.get(canonical)
        if density is not None:
            return LineWeight(in_base[0] * density, False, "a measure at its held density")
        row = _VOLUME_BY_KEY.get(canonical)
        if (
            row is not None
            and (not row.units or word in row.units)
            and (not row.require or _has(row.require, written))
        ):
            return LineWeight(
                in_base[0] * row.grams / (row.amount * VOLUME_ML[row.unit]),
                not row.exact,
                f"{row.source}: {row.ref}, {row.wording}",
            )
        if ref is None or not ref.measures or not _allowed(ref, written):
            return None
        measure = next((m for m in ref.measures if m[0] == word), ref.measures[0])
        m_unit, amount, grams, wording, exact = measure
        ml_per_measure = VOLUME_ML.get(m_unit)
        if ml_per_measure is None:
            return None
        return LineWeight(in_base[0] * grams / (amount * ml_per_measure), not exact, f"USDA: {wording}")

    if ref is None or not ref.each or not _allowed(ref, written):
        return None
    if word == "clove":
        if "clove" not in ref.each:
            return None
        grams, wording = ref.each["clove"]
        return LineWeight(quantity * grams, True, f"USDA: {wording}")
    if word in COUNT_WORDS and word in ref.each_units or (word == "stick" and "stick" in ref.each_units):
        if word == "" and not ref.bare_count:
            return None
        size = _SIZE_WORDS.search(written)
        label = size.group(1) if size and size.group(1) in ref.each else ref.default_size
        if label is None or label not in ref.each:
            return None
        grams, wording = ref.each[label]
        return LineWeight(quantity * grams, True, f"USDA: {wording}")
    return None
