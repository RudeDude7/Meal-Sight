"""How every dietary restriction in the extraction vocabulary is actually
enforced. This is the one place that says so.

The extraction vocabulary (mealsight.perception.dietary) has 17 restrictions.
Only five exist as tags in the recipe corpus. The old code sent all 17 to
search as hard tag filters, so the other twelve matched zero recipes and a
request carrying one (a stated peanut allergy, say) produced a refusal instead
of protection. Each restriction now belongs to exactly one group:

  TAG_BACKED          the corpus has a real tag; search filters on it.
  INGREDIENT_ENFORCED checked against each candidate's ingredient list with
                      the whole-word matcher in mealsight.matching.avoid and
                      the term sets in mealsight.matching.protein. Some are
                      PARTIAL: the check is real but is not the whole of the
                      restriction (halal, kosher), and says so.
  UNENFORCED          the system cannot check this. It is stated to the user
                      as not enforced, never silently ignored. This includes
                      all the nutritional restrictions: measured against the
                      real corpus, calculate_nutrition is not reliable enough
                      to filter on (see the note on UNENFORCED below).

THE FIVE TAGS HAVE ONE DEFINITION, HERE. TAG_BACKED restrictions are enforced by the corpus tag, and the
tag is DERIVED by derive_dietary_tags below from the same TAG_RULES that tag_violations checks. The
seeder calls that function; nothing else holds a list of what is meat, dairy, gluten or a nut. It used
to: the seeder had its own blocklist, narrower than this module's, and the two drifted until a fish dish
was tagged vegan. The regression test (tests/test_seed/test_corpus_tags.py) checks every stored tag
against these rules.

The module asserts at import that the four groups together are exactly the
extraction vocabulary, with no overlap. Add a restriction to the vocabulary
without classifying it here and the application fails to start, so a new
restriction can never quietly become a dead tag filter again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from mealsight.matching.avoid import ALLERGEN_GROUPS, ingredient_hits
from mealsight.matching.protein import FISH, POULTRY, RED_MEAT, SHELLFISH
from mealsight.perception.dietary import DIETARY_RESTRICTION_VOCABULARY

# --- group 1: tags the corpus really carries (mealsight.seed.recipe_parsing.derive_dietary_tags) ---
TAG_BACKED: frozenset[str] = frozenset({"vegetarian", "vegan", "dairy-free", "gluten-free", "nut-free"})


# --- group 2: enforced against ingredient lists ---
@dataclass(frozen=True)
class IngredientRule:
    exclude: frozenset[str]
    # An ingredient containing one of these words is not matched ("red wine vinegar" is not alcohol).
    exempt_words: frozenset[str] = frozenset()
    # Kosher-style: a recipe containing a member of BOTH sets violates the rule.
    mixes: tuple[frozenset[str], frozenset[str]] | None = None
    # What the check does NOT cover. Empty when the ingredient check is the whole restriction.
    limitation: str = ""
    # A hit is excused when the ingredient also names one of these ("rice flour", "corn flour", "gluten
    # free").
    safe_qualifiers: frozenset[str] = frozenset()
    # Terms a safe qualifier never excuses ("rice krispies" is malted barley however much rice is in the
    # name).
    qualifier_immune: frozenset[str] = frozenset()


_PORK = frozenset(
    {
        "pork",
        "bacon",
        "ham",
        "lard",
        "pancetta",
        "prosciutto",
        "chorizo",
        "gammon",
        "sausage",
        "salami",
        "pepperoni",
        "guanciale",
    }
)
_ALCOHOL = frozenset(
    {
        "wine",
        "beer",
        "rum",
        "brandy",
        "whisky",
        "whiskey",
        "vodka",
        "sherry",
        "liqueur",
        "cider",
        "sake",
        "vermouth",
        "gin",
        "bourbon",
        "cognac",
        "champagne",
        "prosecco",
        "stout",
        "ale",
        "lager",
        "amaretto",
        "kirsch",
        "marsala",
        "mirin",
        "calvados",
        "tequila",
    }
)
_MEAT = RED_MEAT | POULTRY | {"meat", "lard", "gelatin", "suet", "tallow", "prosciutto", "pancetta", "gammon"}

INGREDIENT_ENFORCED: dict[str, IngredientRule] = {
    "peanut-free": IngredientRule(frozenset({"peanut", "groundnut"})),
    "shellfish-free": IngredientRule(SHELLFISH | {"shellfish", "scampi"}),
    "soy-free": IngredientRule(frozenset({"soy", "soya", "tofu", "tempeh", "edamame", "miso", "tamari"})),
    "egg-free": IngredientRule(frozenset({"egg", "mayonnaise", "mayo", "meringue", "albumen"})),
    # Fish and shellfish are allowed; meat and poultry (including stock, lard, gelatin) are not.
    "pescatarian": IngredientRule(_MEAT),
    "halal": IngredientRule(
        _PORK | _ALCOHOL,
        exempt_words=frozenset({"vinegar"}),
        limitation="Pork and alcohol ingredients are excluded; halal slaughter and certification cannot "
        "be verified from a recipe.",
    ),
    "kosher": IngredientRule(
        _PORK | SHELLFISH | {"shellfish"},
        mixes=(RED_MEAT | POULTRY, ALLERGEN_GROUPS["dairy"]),
        limitation="Pork, shellfish and recipes mixing meat with dairy are excluded; kosher slaughter, "
        "supervision and certification cannot be verified from a recipe.",
    ),
}

# --- the five tag-backed restrictions: the rules that GENERATE the corpus tags and CHECK them ---
#
# Policy (decided 2026-12-26, recorded here because it is a decision and not a fact about food):
#   * Flesh, fish, shellfish, suet, gelatin and anchovy break vegetarian and vegan.
#   * Rennet cheese (parmesan, gruyere, stilton) stays vegetarian. Whether a cheese was set with animal rennet
#     cannot be read from a recipe, and treating all of it as meat would empty the vegetarian corpus. Strict
#     vegetarians should know this; the profile page does not yet say so.
#     REFINED 2026-12-27, not reversed: that convention is for the GENERIC case, where the recipe does not say
#     and the cheese may be either. Parmigiano-Reggiano is a named DOP product whose rules require animal
#     rennet, so there is nothing to be uncertain about: it breaks vegetarian (and, as cheese, vegan and
#     dairy-free). Generic "parmesan" keeps the convention above.
#   * Ingredients that MAY hold animal fat or gelatin and whose recipe does not say (mincemeat, Christmas
# pudding,     shortening, jelly) remove the vegetarian and vegan tags. A tag we cannot verify is not
# asserted: excluding a     recipe by mistake costs one dinner option, including one by mistake fails the
# user's actual requirement.
_FISH_AND_SEAFOOD = (
    FISH | SHELLFISH | ALLERGEN_GROUPS["seafood"] | {"calamari", "scampi", "eel", "roe", "caviar"}
)
_ANIMAL_EXTRA = frozenset(
    {
        "goat",
        "pepperoni",
        "oxtail",
        "offal",
        "tripe",
        "liver",
        "gelatine",  # British spelling of gelatin, already in _MEAT; the word matcher does not fold the e
        "marshmallow",  # set with gelatin
        "worcestershire",  # made with anchovy
    }
)
_UNVERIFIABLE_ANIMAL = frozenset({"mincemeat", "christmas pudding", "shortening", "jelly"})
_NAMED_ANIMAL_RENNET = frozenset(
    {"parmigiano reggiano"}
)  # DOP rules require animal rennet (see the policy above)
_VEGETARIAN_EXCLUDE = _MEAT | _FISH_AND_SEAFOOD | _ANIMAL_EXTRA | _UNVERIFIABLE_ANIMAL | _NAMED_ANIMAL_RENNET
_EGG = INGREDIENT_ENFORCED["egg-free"].exclude
_GLUTEN = frozenset(
    {
        "flour",
        "bread",
        "breadcrumb",
        "pasta",
        "noodle",
        "soy sauce",
        "wheat",
        "barley",
        "rye",
        "couscous",
        "cracker",
        "beer",
        "malt",
        "seitan",
        "spaghetti",
        "macaroni",
        "udon",
        "ramen",
        # Found by auditing the corpus against its own tags (2026-12-26): wheat products the first list
        # lacked.
        "pastry",
        "biscuit",
        "pretzel",
        "penne",
        "fettuccine",
        "fettucine",
        "linguine",
        "lasagne",
        "lasagna",
        "tagliatelle",
        "baguette",
        "naan",
        "pitta",
        "pita",
        "bun",
        "brioche",
        "croissant",
        "semolina",
        "bulgur",
        "spelt",
        "farro",
        "tortellini",
        "ravioli",
        "crouton",
        "filo",
        "phyllo",
        "krispies",  # Rice Krispies are malted barley
        "worcestershire",  # malt vinegar
    }
)

TAG_RULES: dict[str, IngredientRule] = {
    "vegetarian": IngredientRule(_VEGETARIAN_EXCLUDE),
    "vegan": IngredientRule(_VEGETARIAN_EXCLUDE | ALLERGEN_GROUPS["dairy"] | _EGG | frozenset({"honey"})),
    "dairy-free": IngredientRule(ALLERGEN_GROUPS["dairy"]),
    "gluten-free": IngredientRule(
        _GLUTEN,
        safe_qualifiers=frozenset({"rice", "corn", "almond", "coconut", "chickpea", "gluten free", "gf"}),
        qualifier_immune=frozenset({"krispies", "worcestershire", "malt", "barley", "rye", "wheat"}),
    ),
    # Chestnut is a tree nut in ALLERGEN_GROUPS; a chestnut MUSHROOM is a mushroom.
    "nut-free": IngredientRule(ALLERGEN_GROUPS["nut"], exempt_words=frozenset({"mushroom"})),
}
TAG_ORDER: tuple[str, ...] = ("vegetarian", "vegan", "dairy-free", "gluten-free", "nut-free")


# --- ingredients that cannot settle a tag either way: they SUPPRESS it (decided 2026-12-27) ---
#
# An ingredient the lexicon does not recognise blocks nothing: an unknown ingredient proves nothing,
# and treating every unknown as a violation would strip almost every tag. But a SMALL set of
# ingredients are known to come in a compliant and a non-compliant form with the recipe not saying
# which (naan may hold yogurt, a stock cube lactose or wheat, a splash of wine an animal fining
# agent). For these the tag is not asserted.
#
# THE RULE, which is the decision and not the list: suppress a tag where the non-compliant form is
# COMMON, keep it where the compliant form dominates. Plain bread, dried pasta, filo, refined sugar,
# cocoa powder and plain flour are overwhelmingly compliant (or, for sugar, the convention most vegan
# standards follow) and stay unmarked; naan, pastry, processed stock products and chocolate chips are
# often not and are listed. Rennet cheese is NOT here: that is a recorded convention (see the policy
# above), not an ambiguity. Stock is scoped by FORM, not flavour: cubes, bouillon, powder, granules
# and gravy are processed and commonly hold wheat or lactose whatever the flavour; plain "chicken
# stock" or "vegetable stock" may be homemade and is not listed.
#
# A suppressor only withholds a tag at tag-derivation time (derive_dietary_tags, tag_violations, so
# also the corpus guard and the substitute filter). It is not a violation: a photographed loaf is
# never reported as "conflicting" with a vegan restriction (ingredient_violations does not see these),
# because nobody knows that it does. Scopes are per family and follow the convention each community
# actually uses, the same structure as rennet cheese staying vegetarian and bone-char sugar staying
# vegan: flour tortillas, shortcrust and pie crust can hold lard, so they also suppress vegetarian
# (corn tortillas are masa, water and lime, and naan is dairy not lard, so neither does); wine, beer
# and cider are fined with animal products, which vegan standards care about ("vegan wine" is a
# marketed category) and vegetarian ones generally do not, so they suppress vegan only; distilled
# spirits are not fined and are not listed.
@dataclass(frozen=True)
class Suppressor:
    terms: frozenset[str]
    suppresses: frozenset[str]  # restrictions, in the hyphenated spelling of TAG_ORDER
    why: str
    exempt_words: frozenset[str] = frozenset()  # an ingredient with one of these words is not this family


_DAIRY_VEGAN = frozenset({"dairy-free", "vegan"})
# FERMENTED drinks, which are clarified (fined) with animal products. Distilled spirits (brandy, rum,
# whisky, vodka, gin, tequila, liqueurs) are not fined, so they are not here. Halal's _ALCOHOL still has them.
_FINED_DRINKS = frozenset(
    {"wine", "champagne", "prosecco", "sherry", "vermouth", "marsala", "beer", "ale", "lager", "stout"}
    | {"cider", "sake", "mirin"}
)
SUPPRESSORS: tuple[Suppressor, ...] = (
    Suppressor(frozenset({"chocolate"}), _DAIRY_VEGAN, "chocolate is often milk chocolate or holds milk fat"),
    Suppressor(
        frozenset({"naan"}),
        _DAIRY_VEGAN,
        "naan is made with yogurt or milk (plain bread, pita, buns and baguette are usually dairy-free)",
    ),
    Suppressor(
        frozenset({"flour tortilla"}),
        _DAIRY_VEGAN | {"vegetarian"},
        "flour tortillas are often made with lard or milk (corn tortillas are masa, water and lime)",
    ),
    Suppressor(
        frozenset({"shortcrust pastry", "pie crust"}),
        _DAIRY_VEGAN | {"vegetarian"},
        "shortcrust and pie crust are often made with butter or lard",
    ),
    Suppressor(
        frozenset({"puff pastry"}),
        _DAIRY_VEGAN,
        "puff pastry is often all-butter (lard is the shortcrust and pie-crust tradition, not puff)",
    ),
    Suppressor(
        frozenset({"stock cube", "bouillon", "stock powder", "stock granule", "gravy"}),
        frozenset({"dairy-free", "gluten-free"}),
        "stock cubes, bouillon, stock powder and gravy are processed products that commonly hold wheat or "
        "lactose (plain stock, which may be homemade, is not listed)",
    ),
    Suppressor(
        _FINED_DRINKS,
        frozenset({"vegan"}),
        "wine, beer and cider are often fined with isinglass, gelatin or casein (vegan standards care, "
        "vegetarian ones generally do not; distilled spirits are not fined)",
        exempt_words=frozenset({"vinegar"}),
    ),
    Suppressor(
        frozenset({"curry paste", "madras paste"}),
        frozenset({"vegetarian", "vegan"}),
        "curry paste often contains shrimp paste",
    ),
    Suppressor(
        frozenset({"digestive", "caramel", "toffee"}),
        _DAIRY_VEGAN,
        "biscuits, caramel and toffee are usually made with butter or milk",
    ),
    Suppressor(
        frozenset({"enchilada sauce", "barbeque sauce", "barbecue sauce", "bbq sauce", "duck sauce"}),
        frozenset({"gluten-free"}),
        "these sauces are often thickened or flavoured with wheat",
    ),
)

# An ingredient that names the restriction itself ("vegan butter", "gluten free bread") has said which
# form it is.
_STATES_COMPLIANCE: dict[str, frozenset[str]] = {
    "vegetarian": frozenset({"vegetarian", "vegan"}),
    "vegan": frozenset({"vegan"}),
    "dairy-free": frozenset({"vegan", "dairy free", "non dairy"}),
    "gluten-free": frozenset({"gluten free", "gf"}),
}

# --- group 3: not enforced, with the reason that is shown to the user ---
#
# Why the nutritional restrictions are here and not filtered on calculate_nutrition. Measured over
# all 250 recipes (2026-11-06): ingredient coverage exceeds 80% for 189 of them, but the figures are
# built from rough unit-to-gram conversions (a bare "1 onion" is 100 g, volumes are at water density)
# and are not trustworthy even where coverage is high: Kumpir, a baked-potato dish, comes out at 13 g
# carbs per serving and gets the `low_carb` tag, Creamy Tomato Soup at 241 g; sodium runs from 6 mg to
# 33,192 mg per serving because unquantified salt is simply missing; median fat is 60 g per serving.
# Filtering on that would return confidently wrong recipes. Declining is the honest behaviour, and
# the request is answered with an explicit "not enforced" instead of a refusal or a silent pass.
# (Measured on 2026-11-06. Since 2026-12-27 a bare count such as "1 onion" is left out of the sum instead
# of being given 100 g, so those figures are floors with a coverage note, still not a basis for a filter.)
_NUTRITION_REASON = (
    "Nutrition figures are estimated from rough ingredient quantities and are not reliable enough to "
    "filter recipes on"
)
UNENFORCED: dict[str, str] = {
    "low-carb": f"{_NUTRITION_REASON} (a baked-potato dish was estimated at 13 g carbs per serving).",
    "keto": f"{_NUTRITION_REASON}, and keto also depends on fat ratio, which cannot be checked.",
    "low-sodium": "Sodium cannot be estimated reliably: unquantified salt and seasoning are missing "
    "from the totals, and no threshold is defined.",
    "low-fat": "Fat per serving cannot be estimated reliably from rough ingredient quantities, and no "
    "low-fat threshold is defined.",
    "paleo": "Paleo has no single agreed definition, so it cannot be checked mechanically.",
}

_ALL = [TAG_BACKED, frozenset(INGREDIENT_ENFORCED), frozenset(UNENFORCED)]
assert sum(len(g) for g in _ALL) == len(frozenset().union(*_ALL)), "a restriction is in two groups"
assert frozenset().union(*_ALL) == DIETARY_RESTRICTION_VOCABULARY, (
    "mealsight.matching.diet must classify every restriction in the extraction vocabulary exactly once; "
    f"unclassified: {sorted(DIETARY_RESTRICTION_VOCABULARY - frozenset().union(*_ALL))}, "
    f"not in the vocabulary: {sorted(frozenset().union(*_ALL) - DIETARY_RESTRICTION_VOCABULARY)}"
)

assert frozenset(TAG_RULES) == TAG_BACKED == frozenset(TAG_ORDER), "every tag-backed restriction needs a rule"

PARTIAL = frozenset(name for name, rule in INGREDIENT_ENFORCED.items() if rule.limitation)


@dataclass(frozen=True)
class SplitRestrictions:
    tag_filters: list[str]  # corpus-tag spelling (underscores), safe to send to search
    ingredient: list[str]
    unenforced: list[str]


def split_restrictions(restrictions: list[str]) -> SplitRestrictions:
    tag, ingredient, unenforced = [], [], []
    for restriction in restrictions:
        if restriction in TAG_BACKED:
            tag.append(restriction.replace("-", "_"))
        elif restriction in INGREDIENT_ENFORCED:
            ingredient.append(restriction)
        else:  # UNENFORCED, or anything not classified: never a tag filter, always disclosed
            unenforced.append(restriction)
    return SplitRestrictions(tag, ingredient, unenforced)


def _rule_for(restriction: str) -> IngredientRule | None:
    return INGREDIENT_ENFORCED.get(restriction) or TAG_RULES.get(restriction)


@lru_cache(maxsize=32768)
def _term_hits(restriction: str, name: str) -> tuple[str, ...]:
    """The rule's terms one ingredient name contains. Cached: the same names recur across the whole corpus."""
    rule = _rule_for(restriction)
    if rule is None or rule.exempt_words & set(name.lower().replace("-", " ").split()):
        return ()
    hits = ingredient_hits(sorted(rule.exclude), [name])
    if hits and rule.safe_qualifiers and ingredient_hits(sorted(rule.safe_qualifiers), [name]):
        hits = [h for h in hits if h in rule.qualifier_immune]
    return tuple(hits)


def ingredient_violations(restriction: str, ingredient_names: Sequence[str]) -> list[str]:
    """Human-readable reasons the ingredient list breaks the restriction ('peanut (peanut butter)').

    Works for the ingredient-enforced restrictions and for the five tag-backed ones (the rules the corpus tags
    are derived from)."""
    rule = _rule_for(restriction)
    if rule is None:
        return []
    found = [f"{term} ({name})" for name in ingredient_names for term in _term_hits(restriction, name)]
    if rule.mixes:
        names = [
            n for n in ingredient_names if not (rule.exempt_words & set(n.lower().replace("-", " ").split()))
        ]
        meat = [n for n in names if ingredient_hits(sorted(rule.mixes[0]), [n])]
        dairy = [n for n in names if ingredient_hits(sorted(rule.mixes[1]), [n])]
        if meat and dairy:
            found.append(f"meat and dairy together ({meat[0]} with {dairy[0]})")
    return found


@lru_cache(maxsize=32768)
def _suppression_reasons(restriction: str, name: str) -> tuple[str, ...]:
    out: list[str] = []
    stated = _STATES_COMPLIANCE.get(restriction, frozenset())
    if stated and ingredient_hits(sorted(stated), [name]):
        return ()
    lowered = set(name.lower().replace("-", " ").split())
    for rule in SUPPRESSORS:
        if restriction not in rule.suppresses or rule.exempt_words & lowered:
            continue
        for term in ingredient_hits(sorted(rule.terms), [name]):
            out.append(f"{term} ({name}): not verifiable, {rule.why}")
            break
    return tuple(out)


def suppression_reasons(restriction: str, ingredient_names: Sequence[str]) -> list[str]:
    """Why these ingredients withhold the tag without breaking it (see SUPPRESSORS)."""
    return [why for name in ingredient_names for why in _suppression_reasons(restriction, name)]


def tag_violations(tag: str, ingredient_names: Sequence[str]) -> list[str]:
    """Why a recipe with these ingredients may NOT carry this tag (gluten_free or gluten-free): an ingredient
    that breaks it, or one that cannot be verified either way (SUPPRESSORS)."""
    restriction = tag.replace("_", "-")
    return ingredient_violations(restriction, ingredient_names) + suppression_reasons(
        restriction, ingredient_names
    )


def derive_dietary_tags(ingredient_names: Sequence[str]) -> list[str]:
    """The corpus tags a recipe with these ingredients earns, in a fixed order (vegetarian, vegan, dairy_free,
    gluten_free, nut_free). A tag is granted only when NO ingredient breaks it and none is a known-ambiguous
    one that suppresses it (SUPPRESSORS): an ingredient this module does not recognise blocks nothing and
    proves nothing. The seeder calls this; so does the check on every
    substitute and every ticked what-if ingredient, so there is one answer to "is this vegetarian"."""
    return [t.replace("-", "_") for t in TAG_ORDER if not tag_violations(t, ingredient_names)]


def violated_ingredient_restrictions(restrictions: list[str], ingredient_names: list[str]) -> list[str]:
    out: list[str] = []
    for restriction in restrictions:
        for reason in ingredient_violations(restriction, ingredient_names):
            out.append(f"{restriction}: {reason}")
    return out


def describe_enforcement(restriction: str) -> str:
    """One honest sentence on how a restriction is checked (or that it is not)."""
    if restriction in TAG_BACKED:
        return f"{restriction}: checked against the recipe's {restriction} tag."
    if restriction in INGREDIENT_ENFORCED:
        rule = INGREDIENT_ENFORCED[restriction]
        base = f"{restriction}: checked against the recipe's ingredient list."
        return f"{base} {rule.limitation}".strip()
    return f"{restriction}: NOT enforced. {UNENFORCED.get(restriction, 'The system cannot verify it.')}"


# Re-exported so callers have one import for the term sets this module is built from.
__all__ = [
    "FISH",
    "INGREDIENT_ENFORCED",
    "PARTIAL",
    "TAG_BACKED",
    "UNENFORCED",
    "SplitRestrictions",
    "TAG_ORDER",
    "TAG_RULES",
    "derive_dietary_tags",
    "describe_enforcement",
    "ingredient_violations",
    "split_restrictions",
    "tag_violations",
    "violated_ingredient_restrictions",
]
