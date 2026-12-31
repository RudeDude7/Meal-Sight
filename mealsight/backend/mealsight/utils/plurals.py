"""The ONE rule for saying a count beside a noun: "1 tomato", "2 tomatoes", "1 bunch", "2 loaves", "0.5 cup".

Everything that writes a number next to a word goes through here (the pantry and grocery amounts, a recipe's
ingredient lines, cook receipts, the trace and the reasoning sentences), so no screen needs its own plural
rule and none can disagree: "1 Tomatoes", "2 pieces -> 1 pieces" and "3 item(s)" were three surfaces with
three rules. The web app has a line-for-line mirror (src/lib/plurals.ts) over the shared vectors in
test_data/plural_vectors.json, which a test on each side checks, the same arrangement as the unit words.

A noun is made singular with the project's singulariser (mealsight.matching.normalize.singularize_word, the
one the matcher uses) and pluralised by `pluralise_word`; a phrase changes in its LAST word ("green onion"
becomes "green onions").
"""

from __future__ import annotations

# Names that are not counted in the plural: "2 garlic", not "2 garlics".
NO_PLURAL = frozenset(
    {"garlic", "mint", "basil", "parsley", "sage", "thyme", "rosemary", "oregano", "cinnamon", "ginger"}
)
# Nouns that take -es after o.
O_ES = frozenset({"potato", "tomato", "mango", "mangoes"})
# Units that are the same word singular and plural.
INVARIANT_UNITS = frozenset({"g", "kg", "ml", "l", "oz", "lb", "tsp", "tbsp", "dl", "cl", "fl oz"})
# Words for "one of the thing" that are written the same however many there are ("5 count").
COUNT_WORD_LABELS = frozenset({"count", "each", "ea", "pc", "whole"})


def _irregular_plurals() -> dict[str, str]:
    # Imported here, not at the top: mealsight.matching imports this module (the matcher's own summary counts
    # things), and mealsight.matching.normalize lives inside that package.
    from mealsight.matching.normalize import IRREGULAR_SINGULARS

    return {singular: plural for plural, singular in IRREGULAR_SINGULARS.items()}


def pluralise_word(word: str) -> str:
    """One lower-case word, pluralised ("loaf" -> "loaves"); a word that is already plural is left alone."""
    if word in NO_PLURAL:
        return word
    irregular = _irregular_plurals()
    if word in irregular:
        return irregular[word]
    if word.endswith("s") and not word.endswith("ss"):
        return word  # already plural ("green onions", "chickpeas")
    if word in O_ES:
        return word + "es"
    if word.endswith(("ss", "x", "ch", "sh")):
        return word + "es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"
    return word + "s"


def _with_case(original: str, word: str) -> str:
    """The word in the capitalisation the original had ("Tomatoes" stays Title case, "TOMATOES" upper)."""
    if original.isupper() and len(original) > 1:
        return word.upper()
    if original[:1].isupper():
        return word[:1].upper() + word[1:]
    return word


def plural_phrase(phrase: str, quantity: float) -> str:
    """The phrase as it reads beside this quantity: plural above one ("0.5 cup" and "1 cup" are not)."""
    if quantity <= 1 or not phrase:
        return phrase
    head, _, last = phrase.rpartition(" ")
    changed = _with_case(last, pluralise_word(last.lower()))
    return f"{head} {changed}" if head else changed


def singular_phrase(phrase: str) -> str:
    """The phrase with its last word singular ("Eggs" -> "Egg", "Chicken Breasts" -> "Chicken Breast")."""
    if not phrase:
        return phrase
    from mealsight.matching.normalize import singularize_word

    head, _, last = phrase.rpartition(" ")
    changed = _with_case(last, singularize_word(last.lower()))
    return f"{head} {changed}" if head else changed


def name_label(name: str, quantity: float) -> str:
    """A counted thing's name beside its count: "Tomatoes" at 1 is "Tomato", "Egg" at 3 is "Eggs"."""
    return singular_phrase(name) if quantity <= 1 else plural_phrase(singular_phrase(name), quantity)


def count_noun(count: float, noun: str) -> str:
    """ "1 item", "2 items", "0 items": a whole count and its noun, with the noun made to agree."""
    word = noun if count == 1 else plural_phrase(singular_phrase(noun), 2)
    shown = str(int(count)) if float(count).is_integer() else f"{count:g}"
    return f"{shown} {word}"


def unit_label(unit: str | None, quantity: float) -> str:
    """A unit word as it reads beside this quantity, however it was typed: "1 bunch", "2 bunches", "1 loaf",
    "2 loaves". Measures (g, ml, tsp) and plain-count words never change; "glass" and "cress" keep their s."""
    from mealsight.matching.normalize import singularize_word
    from mealsight.units import canonical_unit

    text = (unit or "").strip()
    if not text or canonical_unit(text) in INVARIANT_UNITS or text.lower() in COUNT_WORD_LABELS:
        return text
    head, _, last = text.lower().rpartition(" ")
    singular = f"{head} {singularize_word(last)}".strip()
    return plural_phrase(singular, quantity)
