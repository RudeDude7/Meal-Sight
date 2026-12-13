"""Stripping a trailing brand or descriptor that vision fused onto a food name.

The vision prompt asks for the food, not the packaging or brand ("mayonnaise", not "mayonnaise hellmann s").
This is the safety net for names the prompt still fuses. It is conservative, because stripping a word that was
part of the food changes what the item is:

- It only removes words from the END, and only when the words that remain are a known ingredient on their own
  (a shelf-life row, a synonym or an explicit category) and the full name is not one.
- It never strips a word that is itself a food word anywhere in the known vocabulary: "almond butter" keeps
  "butter", "coconut milk" keeps "milk". "sweet potato" is untouched (the full name is known, and no known
  ingredient is "sweet"). A removed word is something no recipe or shelf-life row uses as a food: a brand
  ("dannon", "heinz"), a colour or cap ("blue lid"), or a packaging word ("granulated").
- It is used only on what a PHOTO produced, never on what a person typed or on recipe text.

Risk that remains: a brand that is also a food word ("Heinz Beans") keeps the food word, which is the safe
direction. A wrong strip leaves a row less specific than it should be (the user can rename it); never
stripping leaves a row that matches no recipe and has the 7-day fallback shelf life.
"""

from __future__ import annotations

from collections.abc import Callable, Collection

# Words that describe the pack or its state and are never part of what the food is.
_NON_FOOD_DESCRIPTORS = frozenset(
    {
        "lid", "cap", "blue", "white", "red", "green", "yellow", "black", "granulated", "original", "classic",
        "organic", "natural", "reduced", "fat", "free", "lite", "light", "low", "protein", "style", "brand",
        "unspecified", "unknown", "type", "kind", "variety", "pack", "packet", "pouch", "tub", "bottle",
        "jar", "can", "box", "bag", "carton", "container", "squeeze", "size", "family", "value", "label",
    }
)  # fmt: skip


def food_words(known: Collection[str]) -> frozenset[str]:
    """Every word that appears in any known ingredient name."""
    return frozenset(word for name in known for word in name.split())


def strip_brand_suffix(name: str, is_known: Callable[[str], bool], vocabulary: Collection[str]) -> str:
    """`name` without trailing words that are neither food words nor part of a known ingredient, or
        unchanged.

    `is_known(x)` says whether x is an ingredient the system already understands (a shelf-life row, a
        synonym, a category rule); `vocabulary` is every word used by any known ingredient (see
        food_words).
    """
    words = name.split()
    if len(words) < 2 or is_known(name):
        return name
    foods = vocabulary
    for cut in range(len(words) - 1, 0, -1):
        head = " ".join(words[:cut])
        if not is_known(head):
            continue
        tail = words[cut:]
        # Every dropped word must be a known non-food descriptor, or a word that no ingredient anywhere uses.
        if all(w in _NON_FOOD_DESCRIPTORS or len(w) < 2 or w not in foods for w in tail):
            return head
        return name  # a food word follows ("almond butter"): the longer name is the food
    return name
