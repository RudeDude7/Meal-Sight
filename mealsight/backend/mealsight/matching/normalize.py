"""Ingredient name normalization: turns messy, free-text ingredient names
("Freshly chopped parsley", "a can of chopped tomatoes", "Sweet Potatoes")
into a stable, comparable form ("parsley", "chopped tomato" -> "tomato",
"sweet potato"), so the matcher can compare a recipe's ingredient names
against a pantry's ingredient names as plain strings.

Pure, deterministic, no network or database access — every function here
takes a string in and returns a string out.
"""

from __future__ import annotations

import re
import unicodedata

# Packaging/container words: describe how the ingredient was packaged, not
# what it is. "a" and "of" are included because they show up constantly in
# phrases like "a can of chopped tomatoes" and carry no identity either.
_CONTAINER_WORDS = frozenset(
    {
        "carton",
        "jar",
        "jarred",
        "bottle",
        "bottled",
        "container",
        "tub",
        "packet",
        "package",
        "packaged",
        "bag",
        "bagged",
        "box",
        "boxed",
        "can",
        "canned",
        "of",
        "a",
    }
)

# Preparation modifiers named in the spec: how an ingredient was prepped,
# not what it is.
_SPEC_PREP_MODIFIERS = frozenset(
    {
        "chopped",
        "diced",
        "minced",
        "sliced",
        "fresh",
        "frozen",
        "cooked",
        "raw",
        "large",
        "small",
        "boneless",
        "skinless",
    }
)

# Additional modifiers actually observed in the seeded recipes.ingredients
# data during the phase 2 data audit (e.g. "Freshly chopped parsley",
# "Cubed Feta cheese", "shredded Monterey Jack cheese", "free-range eggs,
# beaten", "chilled butter") — same "describes prep, not identity" category
# as the ones above, just not enumerated in the original spec list.
_EXTRA_PREP_MODIFIERS = frozenset(
    {
        "freshly",
        "cubed",
        "grated",
        "crushed",
        "ground",
        "peeled",
        "shredded",
        "beaten",
        "chilled",
        "softened",
        "melted",
        "ripe",
        "whole",
        "plain",
        "dried",
        "cold",
        "warm",
        "hot",
        "finely",
        "roughly",
        # How it was made or sold, not what it is: someone holding butter can cook with "unsalted butter".
        "organic",
        # Potato varieties: a potato is a potato for the purpose of cooking with one.
        "charlotte",
        "floury",
        "waxy",
        "maris",
        "mari",  # "maris" after the singulariser
        "piper",
        "russet",
        "yukon",
    }
)

# Multi-word modifiers (the hyphen is already a space when these run). A single word of these ("semi", "fat",
# "free", "range", "extra") would be wrong to strip on its own ("semi-sweet chocolate", "king prawn").
_PHRASE_MODIFIERS = (
    "semi skimmed",
    "full fat",
    "low fat",
    "reduced fat",
    "fat free",
    "free range",
    "extra virgin",
)
_PHRASE_MODIFIERS_RE = re.compile(r"\b(?:" + "|".join(_PHRASE_MODIFIERS) + r")\b")

# These change what a recipe NEEDS not at all (butter for "unsalted butter", milk for "semi-skimmed milk") but
# they change the NUTRITION: unsalted butter has 11 mg of sodium per 100 g, salted 643; semi-skimmed milk has
# 46 kcal, whole 61. So matching drops them and the nutrition table keeps them (nutrition_key below).
_NUTRITIONAL_PHRASES = ("semi skimmed", "full fat", "low fat", "reduced fat", "fat free")
_PHRASE_MODIFIERS_RE_NO_NUTRITION = re.compile(
    r"\b(?:" + "|".join(p for p in _PHRASE_MODIFIERS if p not in _NUTRITIONAL_PHRASES) + r")\b"
)

_NUTRITIONAL_WORDS = frozenset({"salted", "unsalted", "skimmed"})
_PREP_MODIFIERS = _SPEC_PREP_MODIFIERS | _EXTRA_PREP_MODIFIERS | _NUTRITIONAL_WORDS

# Multi-word ingredients that must never be collapsed down to one of their
# own component words, since the result would be a genuinely different
# ingredient (a sweet potato is not a potato; cream cheese is not cream).
# Each entry is stored as a tuple of its own already-singularized words, so
# it can be matched against a word list that's already been through
# singularize_word. Sourced from
# backend/tests/test_seed/test_synonyms_distinctness.py's DISTINCT_PAIRS
# plus a few more of the same shape found in the real seeded ingredient
# data (rice flour / corn flour, both genuinely gluten-free and not to be
# confused with plain "flour").
PROTECTED_TERMS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("sweet", "potato"),
        ("cream", "cheese"),
        ("sour", "cream"),
        ("coconut", "milk"),
        ("coconut", "cream"),
        ("peanut", "butter"),
        ("cocoa", "butter"),
        ("cocoa", "powder"),
        ("green", "onion"),
        ("spring", "onion"),
        ("chicken", "stock"),
        ("beef", "stock"),
        ("vegetable", "stock"),
        ("brown", "sugar"),
        ("icing", "sugar"),
        ("rice", "flour"),
        ("corn", "flour"),
        ("almond", "flour"),
        ("rice", "noodle"),
        ("cream", "cheese", "frosting"),
        ("nut", "butter"),
        ("tomato", "paste"),
        ("tomato", "puree"),
        ("olive", "oil"),
        ("sesame", "oil"),
        ("soy", "sauce"),
        ("fish", "sauce"),
        ("oyster", "sauce"),
        ("hot", "sauce"),
        # A modifier that is usually preparation but, on these foods, makes a different ingredient: someone
        # holding apricots cannot cook a recipe that wants dried apricots, nor yoghurt one that wants frozen
        # yoghurt. (KNOWN_ISSUES 31.) Everything else the modifier lists strip stays stripped: frozen peas are
        # peas, dried oregano is oregano, ground cumin is cumin.
        ("frozen", "yogurt"),
        ("dried", "apricot"),
        ("dried", "fruit"),
        ("dried", "cranberry"),
        ("dried", "fig"),
        ("dried", "mango"),
        ("dried", "tomato"),
        ("dried", "mushroom"),
        ("ground", "almond"),
        ("ground", "hazelnut"),
        ("ground", "walnut"),
        ("ground", "pecan"),
        ("ground", "ginger"),
        ("plain", "chocolate"),
        ("whole", "wheat"),
        ("hot", "chocolate"),
        ("hot", "pepper"),
        ("salted", "cod"),
    }
)

_CONNECTORS = frozenset({"or", "and", "with"})

_NON_WORD_RE = re.compile(r"[^a-z0-9\s]")

# Letters that do not decompose into a base letter plus a combining mark, so NFKD alone leaves them
# non-ASCII (and the regex above would turn each into a space: "straße" -> "stra e"). Each maps to
# the spelling a keyboard without them would type. Registered in eval provenance: it decides what
# every name becomes, so a change to it must be attributable.
ACCENT_LETTER_MAP = {
    "ß": "ss",
    "æ": "ae",
    "œ": "oe",
    "ø": "o",
    "ł": "l",
    "đ": "d",
    "ð": "d",
    "þ": "th",
    "ı": "i",
    "Æ": "AE",
    "Œ": "OE",
    "Ø": "O",
    "Ł": "L",
    "Đ": "D",
    "Ð": "D",
    "Þ": "Th",
}

# Prepositions left stranded when the container/prep words around them are stripped
# ("strawberries in a container" -> "strawberry in").
_DANGLING_WORDS = frozenset({"in", "of", "on", "from", "for", "to", "at", "by", "into", "inside"})


def fold_accents(text: str) -> str:
    """Folds accented Latin letters to their plain ASCII base ("crème" -> "creme", "jalapeño" ->
    "jalapeno") so a name typed with or without the accent is one ingredient. Decomposes (NFKD),
    drops the combining marks, and maps the few letters that do not decompose (ACCENT_LETTER_MAP).
    Runs BEFORE lowercasing so the capital forms fold too. Letters of other scripts are left
    alone: they are still not ingredients this matcher can compare."""
    # A vulgar fraction ("½") is a quantity, not a letter of the name. NFKD would turn it into "1⁄2", which
    # the regex then splits into the digits "1 2" and leaves in the key ("½ avocado" -> "1 2 avocado"). It is
    # dropped, as it always was (a name never carried its quantity), so the ingredient still matches.
    text = "".join(" " if "<fraction>" in unicodedata.decomposition(ch) else ch for ch in text)
    mapped = "".join(ACCENT_LETTER_MAP.get(ch, ch) for ch in text)
    decomposed = unicodedata.normalize("NFKD", mapped)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_WHITESPACE_RE = re.compile(r"\s+")

# Words a naive "strip trailing s" rule would mangle — already singular,
# not plurals of some shorter word.
UNCOUNTABLE_EXCEPTIONS = frozenset(
    {
        "hummus",
        "couscous",
        "asparagus",
        "molasses",
        "citrus",
        "chives",
        "greens",
        "grits",
        "oats",
        "peas",
        "brussels",
        "swiss",
        "christmas",
        "madras",
        "frais",
        "this",
        "plus",
        "status",
        "pastis",
        "khus",
        "mars",
    }
)

# Verb forms and other non-ingredient words ending in "s". A name can carry a hedge sentence
# ("Meat looks like ham or pork"), and a rule that strips an "s" from a plural noun strips it from
# a verb just as happily ("looks" -> "look" is wrong; the stored words must be the ones typed).
NOT_PLURAL_WORDS = frozenset(
    {
        "looks",
        "seems",
        "appears",
        "contains",
        "includes",
        "resembles",
        "says",
        "gives",
        "holds",
        "keeps",
        "needs",
        "shows",
        "stays",
        "uses",
        "makes",
        "comes",
        "goes",
        "means",
        "tastes",
        "smells",
        "sounds",
        "ones",
        "themselves",
    }
)

# Plurals whose singular does not follow the "ies" -> "y" rule (a chilli, not a chilly).
IRREGULAR_SINGULARS = {
    "leaves": "leaf",
    "loaves": "loaf",
    "halves": "half",
    "chillies": "chilli",
    "cookies": "cookie",
    "brownies": "brownie",
    "smoothies": "smoothie",
    "veggies": "veggie",
    "zucchinis": "zucchini",
    "krispies": "krispies",
    "fries": "fries",
}


def singularize_word(word: str) -> str:
    if word in UNCOUNTABLE_EXCEPTIONS or word in NOT_PLURAL_WORDS:
        return word
    if word in IRREGULAR_SINGULARS:
        return IRREGULAR_SINGULARS[word]
    if len(word) <= 3:
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("oes"):
        return word[:-2]
    if word.endswith(("ches", "shes", "xes", "sses")):
        return word[:-2]
    if word.endswith("us"):
        # "citrus", "asparagus", "hummus": no plural noun an ingredient list uses ends this way.
        return word
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _protect_multi_word_terms(words: list[str]) -> list[str]:
    """Glues any contiguous run of words matching a PROTECTED_TERMS tuple
    into a single underscore-joined token, so a later pass that strips
    container/prep words word-by-word can't reach inside it and break it
    apart. Longer terms are tried first so a 3-word protected phrase isn't
    pre-empted by a 2-word one that happens to be a prefix of it."""
    protected_sorted = sorted(PROTECTED_TERMS, key=len, reverse=True)
    result: list[str] = []
    i = 0
    while i < len(words):
        matched_term: tuple[str, ...] | None = None
        for term in protected_sorted:
            end = i + len(term)
            if end <= len(words) and tuple(words[i:end]) == term:
                matched_term = term
                break
        if matched_term is not None:
            result.append("_".join(matched_term))
            i += len(matched_term)
        else:
            result.append(words[i])
            i += 1
    return result


def nutrition_key(name: str) -> str:
    """The key a name is looked up under in the NUTRITION table: the matching key, but with the modifiers that
    change nutrition kept ("unsalted butter", "semi skimmed milk")."""
    return normalize_ingredient(name, keep_nutritional=True)


def normalize_ingredient(name: str, *, keep_nutritional: bool = False) -> str:
    """Normalizes a free-text ingredient name into a stable, comparable
    form: lowercased, punctuation stripped, container/packaging words and
    preparation modifiers removed, plurals singularized — while never
    collapsing a protected multi-word ingredient (see PROTECTED_TERMS)
    down to one of its own component words.
    """
    if not name:
        return ""

    # An apostrophe is part of a word ("Hellmann's"), not a gap between two; an ampersand is "and".
    # Both used to become a space, leaving a stray "s" or a missing word.
    lowered = (
        fold_accents(name)
        .lower()
        .replace("'", "")
        .replace("\u2019", "")
        .replace("&", " and ")
        .replace("-", " ")
    )
    cleaned = _NON_WORD_RE.sub(" ", lowered)
    if keep_nutritional:
        cleaned = _PHRASE_MODIFIERS_RE_NO_NUTRITION.sub(" ", cleaned)
    else:
        cleaned = _PHRASE_MODIFIERS_RE.sub(" ", cleaned)
    words = [w for w in _WHITESPACE_RE.split(cleaned) if w]

    singularized = [singularize_word(w) for w in words]
    protected = _protect_multi_word_terms(singularized)

    dropped = _PREP_MODIFIERS - _NUTRITIONAL_WORDS if keep_nutritional else _PREP_MODIFIERS
    kept = [w for w in protected if w not in _CONTAINER_WORDS and w not in dropped]
    # Stripping the words on either side of an "or" leaves the "or" stranded ("canned or jarred
    # corn" -> "or corn").
    while kept and kept[0] in _CONNECTORS:
        kept.pop(0)
    while kept and kept[-1] in _CONNECTORS:
        kept.pop()
    # Stripping a container word can strand its preposition ("strawberries in a container").
    while kept and kept[-1] in _DANGLING_WORDS:
        kept.pop()
        while kept and kept[-1] in _CONNECTORS:
            kept.pop()
    while kept and kept[0] in _DANGLING_WORDS:
        kept.pop(0)

    normalized = " ".join(w.replace("_", " ") for w in kept)
    return _WHITESPACE_RE.sub(" ", normalized).strip()
