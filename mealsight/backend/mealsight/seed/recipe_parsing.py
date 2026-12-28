"""Pure, deterministic transformation logic for turning a TheMealDB recipe
record into MealSight's recipes.db row shape.

Nothing in this module makes a network call, touches a database, or calls
an LLM — every function here takes plain data in and returns plain data
out, which is what makes it possible to unit test all of it against fixed
inputs with no live API and no live database.
"""

from __future__ import annotations

import re
from typing import Any, Literal

Importance = Literal["critical", "important", "optional"]

# ---------------------------------------------------------------------------
# Measure parsing
# ---------------------------------------------------------------------------

_UNICODE_FRACTIONS: dict[str, str] = {
    "¼": " 1/4",
    "½": " 1/2",
    "¾": " 3/4",
    "⅓": " 1/3",
    "⅔": " 2/3",
    "⅕": " 1/5",
    "⅖": " 2/5",
    "⅗": " 3/5",
    "⅘": " 4/5",
    "⅙": " 1/6",
    "⅚": " 5/6",
    "⅛": " 1/8",
    "⅜": " 3/8",
    "⅝": " 5/8",
    "⅞": " 7/8",
}

_NON_NUMERIC_MEASURES = {"", "to taste", "as needed", "for serving", "for garnish"}
_BARE_QUANTITY_WORDS = {"dash", "pinch", "handful", "splash"}

# Longer aliases first so e.g. "tablespoons" matches before "tsp" would ever
# get a chance to misfire on a shared prefix.
_UNIT_ALIASES: list[tuple[str, str]] = [
    ("tablespoons", "tbsp"),
    ("tablespoon", "tbsp"),
    ("tbsp", "tbsp"),
    ("tbsps", "tbsp"),
    # TheMealDB's own abbreviations: "3 tbs" (210 lines), "2 tblsp" (40), "1 tbls" (18). One spelling each
    # of the same measure; before they were listed these lines parsed with no unit and read as bare counts.
    ("tblsp", "tbsp"),
    ("tbls", "tbsp"),
    ("tbs", "tbsp"),
    ("teaspoons", "tsp"),
    ("teaspoon", "tsp"),
    ("tsp", "tsp"),
    ("tsps", "tsp"),
    ("kilograms", "kg"),
    ("kilogram", "kg"),
    ("kg", "kg"),
    ("grams", "g"),
    ("gram", "g"),
    ("g", "g"),
    ("milliliters", "ml"),
    ("millilitres", "ml"),
    ("ml", "ml"),
    ("liters", "l"),
    ("litres", "l"),
    ("liter", "l"),
    ("litre", "l"),
    ("l", "l"),
    ("ounces", "oz"),
    ("ounce", "oz"),
    ("oz", "oz"),
    ("pounds", "lb"),
    ("pound", "lb"),
    ("lbs", "lb"),
    ("lb", "lb"),
    ("cups", "cup"),
    ("cup", "cup"),
    ("cloves", "clove"),
    ("clove", "clove"),
    ("cans", "can"),
    ("can", "can"),
    ("slices", "slice"),
    ("slice", "slice"),
    ("sticks", "stick"),
    ("stick", "stick"),
    ("pinches", "pinch"),
    ("pinch", "pinch"),
    ("dashes", "dash"),
    ("dash", "dash"),
    ("pieces", "piece"),
    ("piece", "piece"),
    ("packets", "packet"),
    ("packet", "packet"),
    # A tin is a can by another name, and a pack a packet. They are kept as written ("1 (400g) tin" is a tin):
    # a line that names its packaging is one whole thing, and cooking will not take a fraction of it.
    ("tins", "tin"),
    ("tin", "tin"),
    ("packs", "packet"),
    ("pack", "packet"),
    ("bunches", "bunch"),
    ("bunch", "bunch"),
    ("handfuls", "handful"),
    ("handful", "handful"),
]

_RANGE_RE = re.compile(
    # A fraction is tried first in each bound: "1/2-3/4 cup" is from a half to three quarters, and trying the
    # whole-number form first read its second bound as 3 (and the line as 1 3/4 cups).
    r"^\s*(?P<low>\d+/\d+|\d+(?:\.\d+)?(?:\s+\d+/\d+)?)\s*(?:-|–|—|to)\s*"
    r"(?P<high>\d+/\d+|\d+(?:\.\d+)?(?:\s+\d+/\d+)?)"
)
_SINGLE_RE = re.compile(r"^\s*(?P<num>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)")


def _parse_number_token(token: str) -> float:
    token = token.strip()
    if " " in token and "/" in token:
        whole_part, frac_part = token.split(" ", 1)
        numerator, denominator = frac_part.split("/")
        return int(whole_part) + int(numerator) / int(denominator)
    if "/" in token:
        numerator, denominator = token.split("/")
        return int(numerator) / int(denominator)
    return float(token)


def _normalize_unicode_fractions(text: str) -> str:
    for glyph, replacement in _UNICODE_FRACTIONS.items():
        text = text.replace(glyph, replacement)
    return text


_UNIT_RE = re.compile(
    r"\b(?:"
    + "|".join(re.escape(alias) for alias, _ in sorted(_UNIT_ALIASES, key=lambda a: -len(a[0])))
    + r")\b"
)
_UNIT_BY_ALIAS = dict(_UNIT_ALIASES)
_BRACKETS_RE = re.compile(r"\([^)]*\)")
# "1-1/2 cups", "2-1/2 cups": a whole number, a hyphen, a fraction. That is two and a half, not the range
# from 2 to 1/2. (A real range has no slash in its second number: "2-3 tbsp".)
_HYPHEN_MIXED_RE = re.compile(r"^(\s*\d+)\s*[-–—]\s*(?=\d+/\d+)")


def _find_unit(remainder: str) -> str | None:
    """The first unit written in `remainder`, reading left to right, with anything in brackets set aside.

    First by position, not by the order of _UNIT_ALIASES: "1 pound (455 grams)" is a pound (the grams are
    the same thing said again), and "1 cup (240 milliliters)" a cup. Reading by list order made the unit
    whichever alias came first in the list, so these read as 1 gram and 1 millilitre, 455 and 240 times too
    small. A unit that appears only inside brackets is not the line's unit ("1 (12 oz.)" is one item).
    """
    match = _UNIT_RE.search(_BRACKETS_RE.sub(" ", remainder.lower()))
    return _UNIT_BY_ALIAS[match.group(0)] if match else None


def parse_measure(raw_measure: str | None) -> tuple[float | None, str | None]:
    """Parses a TheMealDB free-text measure like '1 tbsp', '1/2 cup',
    '400g', '2-3 tomatoes', or 'Dash' into (quantity, unit).

    Handles unicode fraction glyphs (½, ¼, ¾, ...) and ranges ("2-3",
    "2 to 3") by taking the midpoint. Returns (None, None) for measures
    that carry no usable quantity ("", "To taste"), and (None, unit) for
    bare-quantity words like "Dash" or "Pinch" that are meaningful units
    without a number attached.
    """
    if raw_measure is None:
        return None, None

    text = raw_measure.strip()
    normalized = text.lower()

    if normalized in _NON_NUMERIC_MEASURES:
        return None, None
    if normalized in _BARE_QUANTITY_WORDS:
        return None, normalized

    text = _normalize_unicode_fractions(text).strip()

    pack = _PACK_RE.match(text)
    if pack and (pack.group("container") or pack.group("sep") in "x×"):
        # "2 x 400g tins", "1 - 14-ounce can": a count of packs, each of a stated size. The count is the
        # quantity and the packaging, if the line names it, is the unit; the size is parse_stated_amount's.
        container = pack.group("container")
        return float(pack.group("count")), (_find_unit(container) if container else None)

    text = _HYPHEN_MIXED_RE.sub(r"\1 ", text)
    range_match = _RANGE_RE.match(text)
    if range_match:
        low = _parse_number_token(range_match.group("low"))
        high = _parse_number_token(range_match.group("high"))
        quantity: float | None = (low + high) / 2
        remainder = text[range_match.end() :]
        return quantity, _find_unit(remainder)

    single_match = _SINGLE_RE.match(text)
    if single_match:
        quantity = _parse_number_token(single_match.group("num"))
        remainder = text[single_match.end() :]
        return quantity, _find_unit(remainder)

    # No leading number at all (e.g. "Salt and pepper", "For frying") — no
    # quantity, but the whole phrase might still contain a recognizable unit.
    return None, _find_unit(text)


_NUMBER = r"\d+(?:\.\d+)?"
_CONTAINERS = r"can|tin|jar|pack(?:et)?|tub|bottle|carton|box|bag"
# "2 x 400g tins", "1 - 14-ounce can": a count of packs, each of the stated size. With "x" the packaging
# word is optional ("2 x 400g"); with a dash it is required, or "4-5 pound" would read as four packs of
# five pounds.
_PACK_RE = re.compile(
    rf"^\s*(?P<count>{_NUMBER})\s*(?P<sep>[x×–—-])\s*(?P<amount>{_NUMBER})[-\s]*(?P<unit>[A-Za-z]+)\b\.?"
    rf"(?:[-\s]*(?P<container>(?:{_CONTAINERS})s?)\b)?",
    re.I,
)
# "2 (460g) Chicken Legs", "1 (400g) tin", "1 (12 oz.)": the bracketed weight is the weight of the whole line.
_BRACKETED_RE = re.compile(rf"\(\s*(?P<amount>{_NUMBER})\s*(?P<unit>[A-Za-z]+)\.?\s*\)", re.I)
_MEASURED_UNITS = frozenset({"g", "kg", "ml", "l", "oz", "lb"})
# The units that mean "one whole packaged thing": a line in one of these may state what is in the package.
PACKAGING_UNITS = frozenset({"can", "tin", "packet"})


def parse_stated_amount(
    raw_measure: str | None, quantity: float | None, unit: str | None
) -> tuple[float, str] | None:
    """The weight or volume a line states for itself, as (amount, unit), or None.

    Only a bare count ("2 (460g) Chicken Legs", "2 x 400g") or a line in a packaging unit ("1 (400g) tin",
    "1 - 14-ounce can") has one: the recipe wrote how heavy it is, so nothing is guessed. A count of anything
    else keeps its own unit and a weight in brackets there is the same quantity said twice ("1 pound
    (455 grams)"). The amount is for the WHOLE line at the recipe's own servings ("2 (460g) Chicken Legs" is
    460 g of legs, not 920 g). Units are the ones _UNIT_ALIASES already knows (g, kg, ml, l, oz, lb); nothing
    is converted here.
    """
    if quantity is None or not raw_measure or (unit is not None and unit not in PACKAGING_UNITS):
        return None
    text = _normalize_unicode_fractions(raw_measure).strip()
    packs = _PACK_RE.match(text)
    if packs and (packs.group("container") or packs.group("sep") in "x×"):
        stated_unit = _find_unit(packs.group("unit"))
        if stated_unit in _MEASURED_UNITS:
            return round(float(packs.group("count")) * float(packs.group("amount")), 4), str(stated_unit)
        return None
    bracketed = _BRACKETED_RE.search(text)
    if bracketed:
        stated_unit = _find_unit(bracketed.group("unit"))
        if stated_unit in _MEASURED_UNITS:
            return float(bracketed.group("amount")), str(stated_unit)
    return None


# ---------------------------------------------------------------------------
# Instruction splitting and cook-time estimation
# ---------------------------------------------------------------------------

_STEP_PREFIX_RE = re.compile(r"^step\s*\d+\.?\s*", re.IGNORECASE)

_DURATION_RE = re.compile(
    r"(?P<low>\d+)(?:\s*(?:-|to)\s*(?P<high>\d+))?\s*"
    r"(?P<unit>hours?|hrs?|minutes?|mins?|min)\b",
    re.IGNORECASE,
)

_COOKING_VERBS = (
    "bake",
    "roast",
    "simmer",
    "boil",
    "fry",
    "saute",
    "sauté",
    "grill",
    "stew",
    "braise",
    "steam",
    "poach",
    "broil",
    "marinate",
    "chill",
    "rest",
)

STEP_COUNT_BASE_MINUTES = 10
STEP_COUNT_PER_STEP_MINUTES = 5
COOKING_VERB_BONUS_MINUTES = 5
COOKING_VERB_BONUS_CAP_MINUTES = 30


# A paragraph at or under this many words is already one step's worth of text and is left alone.
LONG_STEP_WORDS = 45
# A sentence of this many words or fewer ("Enjoy!", "Stir well.") is a fragment, not a step of its own.
FRAGMENT_WORDS = 3
# Words that end in a period without ending a sentence. "mins." and "min." are deliberately NOT here:
# "Cook for 10 mins. Add the onion." is a real boundary.
_NON_TERMINAL_WORDS = frozenset(
    {"tbsp", "tbs", "tsp", "approx", "oz", "lb", "lbs", "e.g", "i.e", "vs", "no", "st", "dr", "mr", "mrs"}
)
_BOUNDARY_RE = re.compile(r"""[.!?]["')\]]?\s+(?=["'(\[]?[A-Z0-9])""")


# A section number the source text left in front of a heading ("2 Sear the brisket: ..."): a number, a
# space and a capitalised heading that ends in a colon within a few words.
_SECTION_NUMBER_RE = re.compile(r"^\d{1,2}\s+(?=[A-Z][^.:]{0,60}:)")


def _sentences(text: str) -> list[str]:
    """Splits one paragraph into sentences, never inside a number, an abbreviation or a closing bracket."""
    pieces: list[str] = []
    start = 0
    for match in _BOUNDARY_RE.finditer(text):
        end = match.end()
        candidate = text[start:end].strip()
        if candidate.count("(") > candidate.count(")"):
            continue  # still inside a parenthetical aside: its sentences belong together
        last_word = candidate.rstrip(".!?\"')] ").rsplit(None, 1)[-1].lower() if candidate else ""
        if candidate.endswith(('."', ".")) and last_word.rstrip(".") in _NON_TERMINAL_WORDS:
            continue  # "2 tbsp. Sugar" is not a sentence end
        pieces.append(candidate)
        start = end
    tail = text[start:].strip()
    if tail:
        pieces.append(tail)
    return pieces


def split_long_step(text: str, max_words: int = LONG_STEP_WORDS) -> list[str]:
    """Splits one over-long step into real steps on sentence boundaries.

    A step of max_words or fewer is returned unchanged. A parenthetical aside ("(Taste the sauce and
    adjust.)") and a fragment of FRAGMENT_WORDS or fewer ("Enjoy!") stay with the sentence before them
    instead of becoming steps of their own. Splitting is on sentence-ending punctuation followed by a
    capital letter, a digit, or an opening bracket or quote only, so "10-15 minutes", "2-3 minutes", "1.5
    cups", "medium low heat" and a period before a lowercase word are never split points.
    """
    if len(text.split()) <= max_words:
        return [text]
    merged: list[str] = []
    for sentence in (_SECTION_NUMBER_RE.sub("", s) for s in _sentences(text)):
        is_aside = sentence.startswith("(")
        is_fragment = len(sentence.split()) <= FRAGMENT_WORDS
        if merged and (is_aside or is_fragment):
            merged[-1] = f"{merged[-1]} {sentence}"
        else:
            merged.append(sentence)
    # A leading fragment ("Preheat.") has nothing before it to join: fold it into what follows.
    if len(merged) > 1 and len(merged[0].split()) <= FRAGMENT_WORDS:
        merged[1] = f"{merged[0]} {merged[1]}"
        merged.pop(0)
    return merged


def split_paragraphs(raw_instructions: str) -> list[str]:
    """TheMealDB's free-text strInstructions as its paragraphs, 'STEP 1' / 'Step 2' prefixes stripped. This
    is the step count the cook-time heuristic was calibrated on, so it still reads this one."""
    text = raw_instructions.replace("\r\n", "\n").replace("\r", "\n")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paragraphs) <= 1:
        paragraphs = [p.strip() for p in text.split("\n") if p.strip()]

    steps: list[str] = []
    for paragraph in paragraphs:
        cleaned = _STEP_PREFIX_RE.sub("", paragraph).strip()
        if cleaned:
            steps.append(cleaned)
    return steps


def split_steps(raw_instructions: str) -> list[str]:
    """The recipe's instructions as an ordered list of steps: paragraphs first, then any over-long paragraph
    split on sentence boundaries (split_long_step), so one block of method is not shown as one step."""
    return [step for paragraph in split_paragraphs(raw_instructions) for step in split_long_step(paragraph)]


def estimate_cook_time_minutes(instructions: str, step_count: int) -> tuple[int, str]:
    """Estimates cook_time_minutes from instruction text.

    First tries to extract explicit durations ("simmer for 20 minutes",
    "bake for 45-50 mins") and sum them. If none are found, falls back to
    a heuristic based on step count plus a bonus per distinct cooking verb
    mentioned. Returns (minutes, source) where source records which path
    was used — this is what gets stored in cook_time_source.
    """
    total_minutes = 0.0
    found_any = False
    for match in _DURATION_RE.finditer(instructions):
        found_any = True
        low = int(match.group("low"))
        high_group = match.group("high")
        value = (low + int(high_group)) / 2 if high_group else float(low)
        unit = match.group("unit").lower()
        if unit.startswith("h"):
            value *= 60
        total_minutes += value

    if found_any and total_minutes > 0:
        return round(total_minutes), "extracted_from_instructions"

    lowered = instructions.lower()
    verb_bonus = min(
        COOKING_VERB_BONUS_CAP_MINUTES,
        sum(COOKING_VERB_BONUS_MINUTES for verb in _COOKING_VERBS if verb in lowered),
    )
    heuristic_minutes = STEP_COUNT_BASE_MINUTES + step_count * STEP_COUNT_PER_STEP_MINUTES + verb_bonus
    return heuristic_minutes, "heuristic_step_count_and_verbs"


# ---------------------------------------------------------------------------
# Duplicate ingredient lines
# ---------------------------------------------------------------------------

_IMPORTANCE_RANK: dict[str, int] = {"critical": 0, "important": 1, "optional": 2}


def _measure_text(item: dict[str, Any]) -> str:
    raw = str(item.get("raw_measure") or "").strip()
    if raw:
        return raw
    quantity, unit = item.get("quantity"), item.get("unit")
    return " ".join(str(part) for part in (quantity, unit) if part is not None)


# A unit-less quantity is a count ("3", "3 Medium") only when the measure is nothing but a number and an
# optional size word. "5 tbs" parses with no unit (the parser does not know "tbs") and must never be added to
# "6 tblsp" as if both were counts.
_COUNT_MEASURE = re.compile(r"^[\d\s/.¼½¾⅓⅔⅛]*\s*(small|medium|large|extra large)?$", re.IGNORECASE)


def _quantities_add(base: dict[str, Any], item: dict[str, Any]) -> bool:
    if base.get("quantity") is None or item.get("quantity") is None or item.get("unit") != base.get("unit"):
        return False
    if base.get("unit") is not None:
        return True
    return all(_COUNT_MEASURE.match(str(i.get("raw_measure") or "").strip()) for i in (base, item))


def _add_stated_amounts(base: dict[str, Any], item: dict[str, Any]) -> None:
    """Two bare-count lines merged into one: their stated weights add if both have one in the same unit,
    and are dropped otherwise (half a line's weight would be a wrong weight)."""
    first, second = base.get("stated_amount"), item.get("stated_amount")
    if first is not None and second is not None and base.get("stated_unit") == item.get("stated_unit"):
        base["stated_amount"] = round(float(first) + float(second), 4)
        return
    base.pop("stated_amount", None)
    base.pop("stated_unit", None)


def merge_duplicate_ingredients(ingredients: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapses ingredient lines that name the same ingredient into one line.

    TheMealDB lists an ingredient once per use ("Olive Oil 4 tbsp" for frying, "Olive Oil, drizzle" for
    serving), which made one pantry item satisfy two lines and inflated every match score (a recipe with
    five of ten lines matched sat exactly on the can-cook threshold). Two lines are the same ingredient when
    their normalized names are equal (mealsight.matching.normalize, the key the matcher itself uses).

    The first occurrence keeps its position and name. Importance becomes the highest of the lines. Quantities
    are combined when both lines have one in the same unit; otherwise the extra measure is kept as a "notes"
    entry (a second use at a different unit, or "drizzle") so no information is lost and nothing is summed
    across different units. A list with no duplicates is returned unchanged (same objects).
    """
    from mealsight.matching.normalize import normalize_ingredient  # lazy: matching imports this module

    merged: list[dict[str, Any]] = []
    index_by_key: dict[str, int] = {}
    for item in ingredients:
        key = normalize_ingredient(str(item.get("name", ""))) or str(item.get("name", "")).strip().lower()
        if key not in index_by_key:
            index_by_key[key] = len(merged)
            merged.append(dict(item))
            continue
        base = merged[index_by_key[key]]
        if _IMPORTANCE_RANK.get(str(item.get("importance")), 1) < _IMPORTANCE_RANK.get(
            str(base.get("importance")), 1
        ):
            base["importance"] = item["importance"]
        base_qty = base.get("quantity")
        qty, unit = item.get("quantity"), item.get("unit")
        if _quantities_add(base, item) and base_qty is not None and qty is not None:
            base["quantity"] = round(float(base_qty) + float(qty), 4)
            _add_stated_amounts(base, item)
            base["raw_measure"] = " + ".join(m for m in (_measure_text(base), _measure_text(item)) if m)
        elif base_qty is None and qty is not None:
            # The first use had no quantity (drizzle): the quantified use is the line, it becomes a note.
            earlier = _measure_text(base)
            base["quantity"], base["unit"], base["raw_measure"] = qty, unit, item.get("raw_measure")
            if earlier:
                base["notes"] = [*base.get("notes", []), f"plus {earlier}"]
        else:
            extra = _measure_text(item)
            if extra:
                base["notes"] = [*base.get("notes", []), f"plus {extra}"]
    return merged if len(merged) != len(ingredients) else ingredients


# ---------------------------------------------------------------------------
# Ingredient importance assignment
# ---------------------------------------------------------------------------

# Garnishes, toppings, and seasonings — these are real, edible parts of the
# dish, just not what makes-or-breaks whether the recipe "works" if omitted
# or swapped. Matched as whole-word substrings against the normalized
# ingredient name.
GARNISH_AND_SEASONING_TERMS = frozenset(
    {
        "salt",
        "pepper",
        "black pepper",
        "white pepper",
        "salt and pepper",
        "parsley",
        "cilantro",
        "coriander leaves",
        "chives",
        "garnish",
        "sesame seeds",
        "sesame seed",
        "chilli flakes",
        "chili flakes",
        "red pepper flakes",
        "paprika",
        "cinnamon",
        "nutmeg",
        "sprinkle of",
        "lime wedge",
        "lemon wedge",
        "microgreens",
        "sprig",
        "zest",
        "cracked pepper",
        "sea salt",
        "kosher salt",
        "to garnish",
    }
)

PROTEIN_TERMS = frozenset(
    {
        "chicken",
        "beef",
        "pork",
        "lamb",
        "turkey",
        "duck",
        "goat",
        "veal",
        "shrimp",
        "prawn",
        "fish",
        "salmon",
        "tuna",
        "cod",
        "crab",
        "lobster",
        "squid",
        "octopus",
        "bacon",
        "sausage",
        "ham",
        "tofu",
        "tempeh",
        "egg",
        "eggs",
        "beans",
        "chickpeas",
        "lentils",
        "paneer",
    }
)


def _normalize_ingredient_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def _matches_any_term_whole_word(name: str, terms: frozenset[str]) -> bool:
    """Whole-word/whole-phrase containment, not raw substring containment.

    Phase 2.2 verification found a real bug from plain `term in name`
    substring checks: "egg" (a PROTEIN_TERMS entry) matched inside
    "Parmigiano-Reggiano" (the substring "reggiano"[1:4] happens to spell
    "egg"), wrongly making a cheese garnish the recipe's one "critical"
    ingredient. \\b word-boundary matching only matches a term where it
    actually starts and ends a word (or, for a multi-word term like
    "black pepper", starts and ends that whole phrase) — "egg" no longer
    matches inside "reggiano" since there's no word boundary between the
    "r" before it and the "i" after it.

    An optional trailing "s" or "es" is tolerated (the same pluralization
    tolerance frontend/src/lib/wholeWordMatch.ts already applies for the
    identical reason — "prawn" needing to still match "prawns"): a strict
    \\bterm\\b alone would stop NUT_TERMS' own "peanut" from matching an
    ingredient literally named "Peanuts", since the trailing "s" removes
    the word boundary right after "peanut" that \\b requires. Found by a
    real, previously-passing test (test_peanuts_block_nut_free_tag)
    failing the moment whole-word matching replaced substring matching
    here — not spotted by inspection alone.
    """
    return any(re.search(rf"\b{re.escape(term)}(?:es|s)?\b", name) for term in terms)


# KNOWN_ISSUES.md #2's own real fix, built from an actual 15-recipe
# investigation of this exact corpus, not a speculative expansion: a
# curated, deliberately small set of non-protein STARCH/VEGETABLE terms
# that name a dish's own defining ingredient even when the English
# title never says so (Spanish Tortilla never says "potato"; Baingan
# Bharta never says "aubergine"). Checked as its own tier, between
# title-match and the protein-term fallback — the investigation found
# the protein fallback firing on a minor background ingredient (an egg
# in pierogi dough, a splash of chicken stock, a lentil filler) ahead of
# the dish's own real defining staple whenever that staple happened to
# sit later in the ingredient list than any protein-term match; putting
# this tier BEFORE the protein fallback, not after it, is what actually
# fixes that failure mode rather than just adding an alternative that
# never gets reached. Every term here traces to one of the 9 genuine
# misses that investigation found (6/15 sampled recipes reaching zero
# critical or the wrong one via protein-fallback, 3/15 reaching no
# critical ingredient at all) — "aubergine" not "eggplant" for the same
# reason MEAT_TERMS/DAIRY_TERMS already prefer this corpus's own real
# British vocabulary; "farfalle"/"fettuccine" alongside generic "pasta"
# because neither pasta SHAPE name contains the word "pasta" itself.
DEFINING_STAPLE_TERMS = frozenset(
    {"potato", "noodle", "pasta", "farfalle", "fettuccine", "squash", "aubergine"}
)


def assign_importances(recipe_name: str, ingredient_names: list[str]) -> list[Importance]:
    """Assigns critical/important/optional to each ingredient in a recipe,
    in the same order as ingredient_names, using an explicit rule set —
    no LLM, fully deterministic and reproducible for the same input.

    Rule, in order:
      1. At most one ingredient is "critical": the first one (in ingredient
         order) whose name appears in the recipe's own title; failing
         that, the first one matching a DEFINING_STAPLE_TERMS entry (a
         non-protein staple that names the dish even when the title
         doesn't); failing that, the first one matching a known
         PROTEIN_TERMS entry.
      2. Anything matching GARNISH_AND_SEASONING_TERMS is "optional" —
         *unless* it also matches a PROTEIN_TERMS word, in which case the
         protein match wins and it's "important" instead. Without this,
         "Salt Cod" gets marked optional purely because it contains the
         genuine whole word "salt", even though it's a defining protein
         ingredient, not a seasoning — the word "salt" doing double duty
         as both a seasoning and a real ingredient's prefix.
      3. Everything else is "important" (aromatics, sauces, and other core
         flavor components fall here by default).
    """
    normalized = [_normalize_ingredient_name(name) for name in ingredient_names]
    recipe_name_lower = recipe_name.lower()

    critical_index: int | None = None
    for index, name in enumerate(normalized):
        if name and name in recipe_name_lower:
            critical_index = index
            break
    if critical_index is None:
        for index, name in enumerate(normalized):
            if _matches_any_term_whole_word(name, DEFINING_STAPLE_TERMS):
                critical_index = index
                break
    if critical_index is None:
        for index, name in enumerate(normalized):
            if _matches_any_term_whole_word(name, PROTEIN_TERMS):
                critical_index = index
                break

    importances: list[Importance] = []
    for index, name in enumerate(normalized):
        if index == critical_index:
            importances.append("critical")
        elif _matches_any_term_whole_word(
            name, GARNISH_AND_SEASONING_TERMS
        ) and not _matches_any_term_whole_word(name, PROTEIN_TERMS):
            importances.append("optional")
        else:
            importances.append("important")
    return importances


# ---------------------------------------------------------------------------
# Dietary tag derivation
# ---------------------------------------------------------------------------
# There is none here. The corpus tags are derived by mealsight.matching.diet.derive_dietary_tags, from
# the same rules that enforce the restriction at request time. This module used to carry its own meat,
# dairy, egg, honey, nut and gluten blocklists; they were narrower than the enforcing lexicon and drifted
# from it until a snapper dish, an oxtail dish and a pilchard dish were tagged vegetarian. Do not add a
# term list here.


# ---------------------------------------------------------------------------
# Category / area mapping
# ---------------------------------------------------------------------------

# TheMealDB has no true "meal type" (breakfast/lunch/dinner) field — its
# strCategory is the closest available signal, so this is an approximation,
# not a precise mapping. Categories that are really protein/course types
# rather than meal times default to "main".
CATEGORY_TO_MEAL_TYPE: dict[str, str] = {
    "Breakfast": "breakfast",
    "Dessert": "dessert",
    "Starter": "appetizer",
    "Side": "side",
    "Beef": "main",
    "Chicken": "main",
    "Lamb": "main",
    "Pork": "main",
    "Goat": "main",
    "Seafood": "main",
    "Pasta": "main",
    "Vegetarian": "main",
    "Vegan": "main",
    "Miscellaneous": "main",
}


def map_category_to_meal_type(category: str | None) -> str | None:
    if category is None:
        return None
    return CATEGORY_TO_MEAL_TYPE.get(category, "main")


def map_area_to_cuisine(area: str | None, country: str | None) -> str | None:
    if area:
        return area
    return country
