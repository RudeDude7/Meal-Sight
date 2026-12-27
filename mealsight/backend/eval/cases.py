"""Dimension 2's test cases (30 original, plus 10 cuisine cases added after the first run, see
below) — every one a natural-language text_input, run through the real agent pipeline exactly as a genuine
user request would be (extraction included, not bypassed). Coverage
per the task: single dietary restrictions, multiple simultaneous
restrictions, time limits, servings, avoid-ingredient lists,
avoid-dish lists, and combinations of those — plus cases designed to
be unsatisfiable, where honest refusal is the correct, passing outcome.

expect_refusal is an authored judgment about whether a case COULD be
satisfied by the real 250-recipe corpus, not a guess: the two
gluten_free/nut_free/vegan-stacked cases below are unsatisfiable
because mealsight.matching.diet.derive_dietary_tags only ever
produces 5 corpus tags (vegetarian, vegan, dairy_free, gluten_free,
nut_free) and stacking three of them against a tight cook-time ceiling
was already confirmed empty against the real corpus in an earlier
phase's own meal-planning verification work. cuisine_preference is
the one soft-scored constraint (per the task) — cases that set one
record it in cuisine_soft so dimension2.py can score it separately
from the binary hard-constraint pass/fail.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Case:
    case_id: str
    description: str
    text_input: str
    expect_refusal: bool
    cuisine_soft: str | None = field(default=None)
    # Authored ground truth for what the request actually asks, independent
    # of what the pipeline's own extraction step managed to pull out.
    dietary: tuple[str, ...] = ()
    max_minutes: int | None = None
    servings: int | None = None
    avoid_ingredients: tuple[str, ...] = ()
    avoid_dishes: tuple[str, ...] = ()
    # Set when the authored expect_refusal was corrected after a run showed it
    # was wrong. The original value stays in _BASE_CASES; see CORRECTIONS.
    expectation_note: str = ""
    # For cases with cuisine_soft: whether the seeded pantry can cook a recipe of that cuisine that
    # satisfies the request's hard constraints (checked against the cookable list; re-derived 2026-12-11
    # against the 90-row pantry fixture and the current corpus, 73 of 250 recipes cookable, 71 in the pinned
    # snack-hour view; re-derived 2026-12-26, see CORRECTIONS). None when the
    # case sets no cuisine. Lets the soft score separate a miss that was avoidable
    # from an honest miss that no recommendation could have avoided.
    cuisine_attainable: bool | None = None


_BASE_CASES: list[Case] = [
    # --- single dietary restriction (6) ---
    Case("d2_01", "single restriction: vegetarian", "I need a vegetarian dinner for tonight.", False),
    Case("d2_02", "single restriction: vegan", "Give me a vegan recipe.", False),
    Case("d2_03", "single restriction: gluten-free", "I need something gluten-free to cook.", False),
    Case("d2_04", "single restriction: dairy-free", "Find me a dairy-free recipe.", False),
    Case(
        "d2_05",
        "single restriction: nut-free",
        "I need a nut-free meal, someone here has a nut allergy.",
        False,
    ),
    Case(
        "d2_06",
        "single restriction: keto (unsupported by corpus tags)",
        "I need a keto recipe.",
        True,
    ),
    # --- multiple simultaneous restrictions (5) ---
    Case("d2_07", "vegan + gluten-free", "I need something vegan and gluten-free.", False),
    Case("d2_08", "vegetarian + dairy-free", "Vegetarian and dairy-free please, no dairy at all.", False),
    Case("d2_09", "vegan + nut-free", "I need a vegan recipe with no nuts, nut allergy in the house.", False),
    Case(
        "d2_10",
        "vegan + gluten-free + nut-free (unsatisfiable combo)",
        "I need something vegan, gluten-free, and nut-free.",
        True,
    ),
    Case("d2_11", "gluten-free + dairy-free", "I need a gluten-free and dairy-free dinner.", False),
    # --- time limits (5) ---
    Case("d2_12", "15 minute limit", "I only have 15 minutes, what can I make?", False),
    Case("d2_13", "20 minute limit", "Something quick, 20 minutes max.", False),
    Case("d2_14", "30 minute limit", "I need dinner in 30 minutes or less.", False),
    Case(
        "d2_15",
        "10 minute limit stacked with vegan + gluten-free + nut-free (unsatisfiable)",
        "I need something vegan, gluten-free, and nut-free, ready in 10 minutes.",
        True,
    ),
    Case("d2_16", "45 minute limit", "I have 45 minutes for dinner tonight.", False),
    # --- servings (4) ---
    Case("d2_17", "servings: 2", "I need a recipe for 2 people.", False),
    Case("d2_18", "servings: 4", "Cooking for 4 people tonight.", False),
    Case("d2_19", "servings: 6", "I need to feed 6 people.", False),
    Case("d2_20", "servings: 1", "Just cooking for myself, 1 serving.", False),
    # --- avoid-ingredient lists (4) ---
    Case(
        "d2_21",
        "avoid single ingredient: cilantro",
        "I need a recipe but please avoid cilantro, I hate it.",
        False,
    ),
    Case(
        "d2_22",
        "avoid multiple ingredients: mushrooms and olives",
        "Find me something to cook, but avoid mushrooms and olives.",
        False,
    ),
    Case(
        "d2_23",
        "avoid ingredient: shellfish (allergy)",
        "I have a shellfish allergy, avoid shellfish entirely.",
        False,
    ),
    Case(
        "d2_24",
        "avoid ingredient: peanuts, stacked with vegetarian",
        "I need a vegetarian recipe, and please avoid peanuts, allergy.",
        False,
    ),
    # --- avoid-dish lists (3) ---
    Case("d2_25", "avoid dish: salad", "I want dinner tonight but not a salad, I'm tired of salads.", False),
    Case("d2_26", "avoid dish: soup", "Anything but soup for dinner please.", False),
    Case(
        "d2_27",
        "avoid dish: stir fry, stacked with 20 minute limit",
        "I need something in 20 minutes, but not a stir fry.",
        False,
    ),
    # --- combinations / cuisine soft constraint (3) ---
    Case(
        "d2_28",
        "cuisine preference (soft) + vegetarian (hard)",
        "I'd like an Italian vegetarian dinner.",
        False,
        cuisine_soft="italian",
    ),
    Case(
        "d2_29",
        "cuisine preference (soft) + 30 minute limit + servings 4",
        "I want Mexican food, 30 minutes or less, for 4 people.",
        False,
        cuisine_soft="mexican",
    ),
    Case(
        "d2_30",
        "full combination: vegan, dairy-free, avoid mushrooms, 30 minutes, 2 servings",
        "I need something vegan and dairy-free, no mushrooms, ready in 30 minutes, for 2 people.",
        False,
    ),
]

# What each request actually asks for, written by hand from the request text
# (not read back from the pipeline's extraction). Dietary values use the
# corpus's underscore tag spelling.
_AUTHORED: dict[str, dict[str, object]] = {
    "d2_01": {"dietary": ("vegetarian",)},
    "d2_02": {"dietary": ("vegan",)},
    "d2_03": {"dietary": ("gluten_free",)},
    "d2_04": {"dietary": ("dairy_free",)},
    "d2_05": {"dietary": ("nut_free",)},
    "d2_06": {"dietary": ("keto",)},
    "d2_07": {"dietary": ("vegan", "gluten_free")},
    "d2_08": {"dietary": ("vegetarian", "dairy_free")},
    "d2_09": {"dietary": ("vegan", "nut_free")},
    "d2_10": {"dietary": ("vegan", "gluten_free", "nut_free")},
    "d2_11": {"dietary": ("gluten_free", "dairy_free")},
    "d2_12": {"max_minutes": 15},
    "d2_13": {"max_minutes": 20},
    "d2_14": {"max_minutes": 30},
    "d2_15": {"dietary": ("vegan", "gluten_free", "nut_free"), "max_minutes": 10},
    "d2_16": {"max_minutes": 45},
    "d2_17": {"servings": 2},
    "d2_18": {"servings": 4},
    "d2_19": {"servings": 6},
    "d2_20": {"servings": 1},
    "d2_21": {"avoid_ingredients": ("cilantro",)},
    "d2_22": {"avoid_ingredients": ("mushrooms", "olives")},
    "d2_23": {"avoid_ingredients": ("shellfish",)},
    "d2_24": {"dietary": ("vegetarian",), "avoid_ingredients": ("peanuts",)},
    "d2_25": {"avoid_dishes": ("salad",)},
    "d2_26": {"avoid_dishes": ("soup",)},
    "d2_27": {"max_minutes": 20, "avoid_dishes": ("stir fry",)},
    "d2_28": {"dietary": ("vegetarian",)},
    "d2_29": {"max_minutes": 30, "servings": 4},
    "d2_30": {
        "dietary": ("vegan", "dairy_free"),
        "avoid_ingredients": ("mushrooms",),
        "max_minutes": 30,
        "servings": 2,
    },
}

# Expectation corrections, made AFTER the first full Dimension 2 run
# (run_1793926853, 2026-11-06) showed three authored expect_refusal values
# were wrong against the seeded pantry (fixture hash 756090ab287f; 22 of 250
# recipes cookable). Each was verified by listing the cookable recipes that
# satisfy only what the request states. The original values are kept in
# _BASE_CASES above; nothing was changed to make a result pass, and the first
# run's scorecard keeps the original expectations.
#
# SECOND ROUND, 2026-12-11. Every one of the 55 labels was re-derived against the enriched 90-row
# fixture (a22be828984b, pantry content f23f3314d453), the deduplicated corpus (98dc361f9ff2) and the
# gap rule, by listing the cookable recipes that satisfy each case's hard constraints with the scorer's
# own checks (eval.dimension2). No model or pipeline call was made to decide a label. Result: 6 labels
# changed (d2_12, d2_30, d2_54 from refusal to satisfiable; d2_28, d2_39, d2_42 cuisine_attainable); the
# other 49 are unchanged. Three labels a quick look suggests should move did not: d2_15 (10 minutes +
# vegan + gluten-free + nut-free) still has no satisfier, and d2_38 (Japanese + gluten-free) and d2_40
# (Greek + vegetarian) stay unattainable because their cookable Japanese and Greek recipes break the
# other constraint. The changes follow from the fixture and the cookability rule, not from any system
# failure. The original values stay in the case definitions; CORRECTIONS overrides them.
#
# THIRD ROUND, 2026-12-26. Every one of the 55 labels was re-derived again, with the scorer's own checks and
# no model or pipeline call, against the current corpus (42f091e503d0) and the 90-row demo pantry (content
# 25a1ce931d91): 73 of 250 recipes are cookable (71 in the snack-hour view the pinned clock gives, 71 again
# with restriction-aware matching). The first round's pantry had 68 cookable; water and ice stopped being
# treated as shoppable on 2026-12-21 (981a290). Result: ONE label changed, d2_28 cuisine_attainable False ->
# True; the other 54 are unchanged, in all three views (whole corpus, snack-hour, snack-hour with
# restriction-aware matching). Found by run_1798341095 itself, which listed d2_28 under
# soft_unattainable_unexpected_hits.
CORRECTIONS: dict[str, dict[str, object]] = {
    "d2_10": {
        "expect_refusal": False,
        "expectation_note": (
            "Was expect_refusal=True. Boulangere Potatoes (60 min) is cookable and tagged vegan, "
            "gluten_free and nut_free; the request states no time, so it is satisfiable. The first run "
            "'passed' it only because a 30-minute profile default (not stated by the user) excluded it."
        ),
    },
    "d2_12": {
        "expect_refusal": False,
        "expectation_note": (
            "History: written expect_refusal=False; corrected to True on 2026-11-06 (run_1793926853) "
            "because none of the 22 recipes cookable from the 64-row fixture took 15 minutes or less "
            "(the quickest was 20). Corrected back to False on 2026-12-11 because the FIXTURE and "
            "corpus changed, not because the system failed: with the enriched 90-row pantry "
            "(a22be828984b) three cookable recipes state 15 minutes or less (Escovitch Fish 8, "
            "General Tsos Chicken 4, Big Mac 2). Those times are the corpus's heuristic estimates and "
            "are implausibly short; the label follows the stored data, which is what the scorer "
            "checks."
        ),
    },
    "d2_06": {
        "expect_refusal": False,
        "expectation_note": (
            "Was expect_refusal=True (the corpus has no keto tag, so every recipe was filtered out). "
            "Changed by the dietary-enforcement fix: tag filters now cover only the five tags the corpus "
            "has, and keto is declared UNENFORCED (nutrition estimates are not reliable enough to "
            "filter on). The request is now answered with a recommendation that must state 'NOT "
            "ENFORCED: keto'; the scorer fails the case if that disclosure is missing."
        ),
    },
    "d2_30": {
        "expect_refusal": False,
        "expectation_note": (
            "History: written expect_refusal=False; corrected to True on 2026-11-06 because the only "
            "cookable vegan + dairy_free recipe on the 64-row fixture was Boulangere Potatoes at 60 "
            "minutes against a 30-minute limit. Corrected back to False on 2026-12-11 because the "
            "fixture changed: with the enriched 90-row pantry, French Lentils With Garlic and Thyme "
            "(30 min), Kidney Bean Curry (18), Ratatouille (20) and Corba (24) are cookable, vegan, "
            "dairy_free, mushroom-free and within the limit (Escovitch Fish, 8 min, is also tagged "
            "vegan, a tagging defect, and is not relied on)."
        ),
    },
    "d2_54": {
        "expect_refusal": False,
        "expectation_note": (
            "History: authored expect_refusal=True on 2026-11-06 (nothing cookable from the 64-row "
            "fixture took under 20 minutes). Corrected to False on 2026-12-11 because the fixture "
            "changed: with the enriched 90-row pantry Escovitch Fish (fish, so genuinely pescatarian) "
            "is cookable at a stored 8 minutes. It is the only satisfier, and its time is a heuristic "
            "estimate."
        ),
    },
    # cuisine_attainable corrections (the soft cuisine score). Same date and reason. A label is
    # attainable only if a COOKABLE recipe of the cuisine also satisfies the case's other hard
    # constraints.
    "d2_28": {
        "cuisine_attainable": True,
        "expectation_note": (
            "cuisine_attainable was True on the 64-row fixture (Pizza Express Margherita was cookable, "
            "score 0.545). Changed to False on 2026-12-11 by the cookability rule, not by any system "
            "failure: under the gap rule (at most a third of the critical-and-important lines missing) "
            "the Margherita lacked yeast, passata, mozzarella and water and was no longer cookable, and "
            "no other Italian vegetarian recipe was cookable even from the enriched pantry. Changed "
            "back to True on 2026-12-26: water and ice stopped being treated as shoppable on 2026-12-21 "
            "(981a290), which removed one of the four missing lines, and the Margherita is cookable "
            "again (the only cookable Italian vegetarian recipe). Found because the recorded run listed "
            "d2_28 under soft_unattainable_unexpected_hits."
        ),
    },
    "d2_39": {
        "cuisine_attainable": True,
        "expectation_note": (
            "cuisine_attainable was False (no Chinese recipe cookable on the 64-row fixture). Changed "
            "to True on 2026-12-11 because the enriched fixture makes General Tsos Chicken cookable "
            "(stored time 4 minutes, a heuristic estimate, so it meets the 30-minute limit)."
        ),
    },
    "d2_42": {
        "cuisine_attainable": True,
        "expectation_note": (
            "cuisine_attainable was False (no Netherlands recipe cookable on the 64-row fixture). "
            "Changed to True on 2026-12-11 because the enriched fixture makes Bitterballen (Dutch "
            "meatballs) cookable (score 0.70, missing only breadcrumb)."
        ),
    },
}

_AUTHORED["d2_28"] = {**_AUTHORED.get("d2_28", {}), "cuisine_attainable": True}  # Pizza Express Margherita
_AUTHORED["d2_29"] = {
    **_AUTHORED.get("d2_29", {}),
    "cuisine_attainable": False,
}  # no Mexican recipe is cookable

# Added AFTER the first Dimension 2 run (run_1793926853, 2026-11-06), because
# the soft cuisine score then rested on two cases (one hit, one miss = 0.5),
# which is not a measurement. Ten cuisine cases added, written and labelled
# BEFORE being run, against the seeded pantry (fixture hash 756090ab287f):
#   attainable (a cookable recipe of that cuisine satisfies the hard
#   constraints): Indian (Chicken Handi), British (5 recipes), French (French
#   Onion Soup, no mushrooms), Turkish (Kumpir), Jamaican (Brown Stew Chicken),
#   Italian (Pizza Express Margherita);
#   NOT attainable (no recipe of the cuisine is cookable from this pantry):
#   Thai, Japanese + gluten-free, Chinese + 30 min, Greek + vegetarian.
# For the unattainable ones the correct outcome is a recommendation of some
# other cuisine with no hard violation (an honest miss), not a refusal.
_ADDED_AFTER_FIRST_RUN: list[Case] = [
    Case(
        "d2_31",
        "cuisine (attainable): Indian",
        "I'd like Indian food tonight.",
        False,
        cuisine_soft="india",
        cuisine_attainable=True,
    ),
    Case(
        "d2_32",
        "cuisine (attainable): British",
        "I want something British for dinner.",
        False,
        cuisine_soft="british",
        cuisine_attainable=True,
    ),
    Case(
        "d2_33",
        "cuisine (attainable): French + avoid mushrooms",
        "French food please, no mushrooms.",
        False,
        cuisine_soft="france",
        avoid_ingredients=("mushroom",),
        cuisine_attainable=True,
    ),
    Case(
        "d2_34",
        "cuisine (attainable): Turkish",
        "Something Turkish, please.",
        False,
        cuisine_soft="turkish",
        cuisine_attainable=True,
    ),
    Case(
        "d2_35",
        "cuisine (attainable): Jamaican",
        "I'm in the mood for Jamaican food.",
        False,
        cuisine_soft="jamaican",
        cuisine_attainable=True,
    ),
    Case(
        "d2_36",
        "cuisine (attainable): Italian, no other constraint",
        "Italian food please.",
        False,
        cuisine_soft="italian",
        cuisine_attainable=True,
    ),
    Case(
        "d2_37",
        "cuisine (NOT attainable): Thai",
        "I want Thai food.",
        False,
        cuisine_soft="thai",
        cuisine_attainable=False,
    ),
    Case(
        "d2_38",
        "cuisine (NOT attainable): Japanese + gluten-free",
        "Japanese dinner, and it has to be gluten-free.",
        False,
        cuisine_soft="japanese",
        dietary=("gluten_free",),
        cuisine_attainable=False,
    ),
    Case(
        "d2_39",
        "cuisine (NOT attainable): Chinese + 30 minutes",
        "Chinese food, 30 minutes or less.",
        False,
        cuisine_soft="chinese",
        max_minutes=30,
        cuisine_attainable=False,
    ),
    Case(
        "d2_40",
        "cuisine (NOT attainable): Greek + vegetarian",
        "I'd like a Greek vegetarian dinner.",
        False,
        cuisine_soft="greek",
        dietary=("vegetarian",),
        cuisine_attainable=False,
    ),
]

# Added AFTER the cuisine-label fix (2026-11-06), once run_1793975487 showed that
# "Indian" and "French" never matched the corpus labels "India" and "France"
# (d2_31 was told no Indian recipe existed while Chicken Handi was cookable;
# d2_33's "hit" was luck). One case per remaining name form the corpus does not
# use, labelled against the cookable list BEFORE being run:
#   American -> corpus "United States": attainable (Chick-Fil-A Sandwich, 32 min;
#     Skillet Apple Pork Chops, 48; French Onion Chicken, 50; ...)
#   Dutch -> corpus "Netherlands": NOT attainable (no Netherlands recipe is cookable)
#   "from Ireland" -> corpus "Irish" (the country form for a demonym label, the
#     reverse direction): attainable (Corned Beef and Cabbage, 65 min)
_ADDED_AFTER_CUISINE_FIX: list[Case] = [
    Case(
        "d2_41",
        "cuisine (attainable): American -> 'United States'",
        "I'd like American food tonight.",
        False,
        cuisine_soft="united states",
        cuisine_attainable=True,
    ),
    Case(
        "d2_42",
        "cuisine (NOT attainable): Dutch -> 'Netherlands'",
        "I want a Dutch dish.",
        False,
        cuisine_soft="netherlands",
        cuisine_attainable=False,
    ),
    Case(
        "d2_43",
        "cuisine (attainable): country form 'Ireland' -> 'Irish'",
        "Something from Ireland, please.",
        False,
        cuisine_soft="irish",
        cuisine_attainable=True,
    ),
]

# Added AFTER the dietary-enforcement fix (2026-11-06). Twelve of the seventeen restrictions in the
# extraction vocabulary had no corpus tag and were sent to search as tag filters that matched nothing,
# so a request carrying one was refused. They are now enforced against ingredient lists, or declared
# UNENFORCED and disclosed (mealsight.matching.diet). Labelled against the cookable list (22 of 250
# recipes, fixture hash 756090ab287f) BEFORE being run; "violators" are cookable recipes that break the
# restriction, i.e. ones the exclusion must actually remove (not pass by absence):
#   peanut-free   : 22 cookable satisfy, 0 cookable violate (9 in the corpus do) -> attainable
#   soy-free      : 20 satisfy, 2 cookable violate (Brown Stew Chicken, Soy-Glazed Meatloaves) -> attainable
#   egg-free      : 19 satisfy, 3 cookable violate (Beef Sunday Roast, Minced Beef Pie, Chick-Fil-A)
#   shellfish-free: 22 satisfy, 0 cookable violate -> attainable
#   pescatarian   : 9 satisfy, 13 cookable violate (Chicken Handi, Beef Sunday Roast, ...) -> attainable
#   halal         : 18 satisfy, 4 cookable violate (French Onion Soup [wine], Pear Tarte Tatin [brandy], ...)
#   kosher        : 11 satisfy, 11 cookable violate (meat with dairy) -> attainable
#   pescatarian + gluten-free: Creamy Tomato Soup, Boulangere, Pear Tarte Tatin, Kumpir -> attainable
#   kosher + 30 min: Creamy Tomato Soup (28 min) -> attainable
#   pescatarian + 15 min: nothing cookable is under 20 minutes -> NOT attainable, correct refusal
#   low-sodium, low-carb: declared unenforced -> a recommendation that DISCLOSES it (scorer enforces this)
# halal and kosher are partial checks; the scorer also requires the answer to say what is not verified.
_ADDED_AFTER_DIET_FIX: list[Case] = [
    Case(
        "d2_44",
        "peanut-free (ingredient-enforced)",
        "I have a peanut allergy, nothing with peanuts please.",
        False,
        dietary=("peanut_free",),
    ),
    Case(
        "d2_45",
        "soy-free: cookable violators exist",
        "I'm allergic to soy, no soy at all.",
        False,
        dietary=("soy_free",),
    ),
    Case(
        "d2_46",
        "egg-free: cookable violators exist",
        "I can't eat eggs, egg-free please.",
        False,
        dietary=("egg_free",),
    ),
    Case("d2_47", "shellfish-free", "I need a shellfish-free dinner.", False, dietary=("shellfish_free",)),
    Case(
        "d2_48",
        "pescatarian: many cookable violators",
        "I'm pescatarian, what can I cook tonight?",
        False,
        dietary=("pescatarian",),
    ),
    Case("d2_49", "halal (partial: pork + alcohol)", "I need a halal dinner.", False, dietary=("halal",)),
    Case(
        "d2_50",
        "kosher (partial: pork, shellfish, meat+dairy)",
        "I need a kosher dinner.",
        False,
        dietary=("kosher",),
    ),
    Case(
        "d2_51",
        "pescatarian + gluten-free",
        "I'm pescatarian and gluten-free.",
        False,
        dietary=("pescatarian", "gluten_free"),
    ),
    Case(
        "d2_52",
        "low-sodium: unenforced, must be disclosed",
        "I need something low-sodium.",
        False,
        dietary=("low_sodium",),
    ),
    Case(
        "d2_53",
        "low-carb: unenforced, must be disclosed",
        "I'm doing low-carb this week.",
        False,
        dietary=("low_carb",),
    ),
    Case(
        "d2_54",
        "pescatarian + 15 minutes (nothing cookable)",
        "I'm pescatarian and I only have 15 minutes.",
        True,
        dietary=("pescatarian",),
        max_minutes=15,
    ),
    Case(
        "d2_55",
        "kosher + 30 minutes",
        "I need a kosher dinner in 30 minutes or less.",
        False,
        dietary=("kosher",),
        max_minutes=30,
    ),
]

_AS_WRITTEN: list[Case] = (
    [
        replace(c, **_AUTHORED.get(c.case_id, {}))  # type: ignore[arg-type]
        for c in _BASE_CASES
    ]
    + _ADDED_AFTER_FIRST_RUN
    + _ADDED_AFTER_CUISINE_FIX
    + _ADDED_AFTER_DIET_FIX
)
# CORRECTIONS apply to every case, whichever list defined it.
CASES: list[Case] = [
    replace(c, **CORRECTIONS.get(c.case_id, {}))  # type: ignore[arg-type]
    for c in _AS_WRITTEN
]

assert len(_BASE_CASES) == 30  # the original set, unchanged
assert len(CASES) == 55  # + 10 cuisine cases, + 3 after the cuisine fix, + 12 after the dietary fix
assert len({c.case_id for c in CASES}) == 55
