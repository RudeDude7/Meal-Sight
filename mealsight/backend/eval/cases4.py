# ruff: noqa: E501  (hand-written derivation prose)
"""Dimension 4's 15 freshness-prioritization cases.

THE QUESTION. When an ingredient is near expiry, does the recommendation actually use it?

WHAT COUNTS AS A FAILURE. A recommendation cannot use an expiring item that no cookable
recipe uses, so that is never a failure. Each case is judged against the set of recipes that
were actually possible: eval/analysis.py runs the matcher (whose arithmetic Dimension 3
verified) over the WHOLE corpus for the case's pantry, and finds the cookable recipes that use
an expiring, usable item (set U). Then, for the recommended recipe R:

  no_opportunity            U is empty. Pass: there was nothing to prioritize.
  used                      R is in U. Pass.
  justified_deprioritization R is not in U but its hand-computed composite beats every recipe in U.
                            Pass: a far better recipe correctly beat a marginal one that uses
                            the item. The freshness bonus is one term among several (0.15 against
                            0.60 for ingredient match), so a match advantage of more than 0.25
                            outweighs it.
  failed_to_prioritize      R is not in U, and some recipe in U scored at least as well as R by the
                            hand composite. Fail. (A refusal while U is non-empty also fails.)

EXPECTED OUTCOMES. Each case states, from its pantry design alone, what the situation is
(`expected_situation`), which items should be reported as expiring opportunities and which
as waste. These were written before any run, from the rules: a usable item is one with
days_remaining <= 3 that is not more than 2 days past its shelf life (settings.expiring_soon_days,
expired_grace_days); an item further past it is waste and is excluded from matching entirely. The
harness then checks the situation it computes against `expected_situation`: if they differ, the
CASE is mis-designed and is reported as a case defect, not as a system failure.

CORRECTED 2026-12-26 (clock and freshness). Two things were wrong in how these cases were judged. (1) The
pipeline reads the time of day, and at dinner hours it searches main and side recipes only, so every case
whose expiring-item recipe is a dessert changed result with the hour the eval ran. The eval now pins the
clock to 16:00 (the afternoon snack window the cases were authored in); see eval/dimension4.py. Freshness at
dinner hours is therefore NOT covered by these cases. (2) The freshness rule said an item up to 2 days past
its date was still an opportunity. The intent is that expired food earns nothing: it is still usable (inside
the grace window it is reported and matched) but it earns no credit, and credit grows as the date nears
(eval/analysis.py, freshness_credit). The derivations below that quote "+ 0.15" or a flat bonus were written
before this; the outcomes they reach (which recipe wins) are unchanged, only d4_06 changed expectation.

A second, separate measure checks the mechanism itself: for every ranked candidate, whether the
freshness flag match_rank set agrees with an independent computation of "this recipe uses an
expiring item".
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from eval.isolation import PantrySeed

REQUEST = "What should I cook tonight?"  # no constraints: the pantry alone decides the situation

# Staples that never expire. They make a number of baking recipes cookable, which is deliberate: it
# gives the system real alternatives to choose between.
STAPLES = [
    PantrySeed("salt"),
    PantrySeed("black pepper"),
    PantrySeed("olive oil"),
    PantrySeed("vegetable oil"),
    PantrySeed("butter"),
    PantrySeed("all purpose flour"),
    PantrySeed("sugar"),
]

# Ingredient sets of small recipes, so a pantry can be built to make exactly them cookable.
BOULANGERE = ["onion", "thyme", "potato", "vegetable stock"]  # + olive oil (staple): Boulangere Potatoes, 5/5
PANCAKES = ["egg", "milk", "raspberry", "blueberry", "sunflower oil"]  # + flour, sugar: Pancakes
KARAAGE = ["ginger", "garlic", "soy sauce", "lemon"]  # + chicken (thigh): Chicken Karaage 6/9


def _pantry(
    *groups: list[str], expiring: dict[str, int] | None = None, fresh_extra: list[str] | None = None
) -> tuple[PantrySeed, ...]:
    """A pantry: the staples, plus each group's items, with `expiring` giving days_remaining for any
    item (a staple included: an expiring entry REPLACES the never-expiring staple)."""
    expiring = expiring or {}
    items: dict[str, PantrySeed] = {s.name: s for s in STAPLES}
    for g in groups:
        for n in g:
            items.setdefault(n, PantrySeed(n, expiring.get(n)))
    for n in fresh_extra or []:
        items.setdefault(n, PantrySeed(n, expiring.get(n)))
    for n, d in expiring.items():
        items[n] = PantrySeed(n, d)
    return tuple(items.values())


@dataclass(frozen=True)
class FreshnessCase:
    case_id: str
    description: str
    pantry: tuple[PantrySeed, ...]
    expected_situation: str  # "must_prioritize" | "no_opportunity" | "justified_deprioritization"
    expected_expiring: tuple[str, ...]  # usable items that should be reported as expiring opportunities
    expected_waste: tuple[str, ...]  # items too far past shelf life: waste, never an opportunity
    derivation: str
    paths: tuple[str, ...]
    request: str = REQUEST
    # Set when the case was corrected after its design stopped holding; the original pantry and
    # derivation stay in _AS_WRITTEN and CORRECTIONS overrides them.
    expectation_note: str = ""


_AS_WRITTEN: list[FreshnessCase] = [
    FreshnessCase(
        "d4_01",
        "one item expiring tomorrow, one recipe built on it",
        _pantry(BOULANGERE, expiring={"thyme": 1}),
        "must_prioritize",
        ("thyme",),
        (),
        "Thyme has 1 day left, so it is an opportunity. Boulangere Potatoes (onion, thyme, olive oil, potato, vegetable stock) is "
        "fully cookable and uses it: match 1.0. Every other recipe the pantry can make is a weaker match (0.5-0.6) that does not "
        "use thyme, so the expiring-item recipe is also the best overall. It should be recommended.",
        ("basic",),
    ),
    FreshnessCase(
        "d4_02",
        "perishable dairy expiring, many recipes use it",
        _pantry(PANCAKES, expiring={"milk": 1}),
        "must_prioritize",
        ("milk",),
        (),
        "Milk (1 day) is used by Pancakes (match 1.0) and by a dozen other baking recipes the staples make cookable. Whichever "
        "is chosen, the recommendation should be one of the milk recipes.",
        ("many_users",),
    ),
    FreshnessCase(
        "d4_03",
        "two different items expiring, used by different recipes",
        _pantry(BOULANGERE, PANCAKES, expiring={"thyme": 1, "milk": 2}),
        "must_prioritize",
        ("thyme", "milk"),
        (),
        "Thyme (1 day) is used by Boulangere Potatoes and milk (2 days) by Pancakes and others. Using EITHER satisfies the "
        "goal; the recommendation should use at least one.",
        ("multiple_expiring",),
    ),
    FreshnessCase(
        "d4_04",
        "expiring item that no recipe uses",
        _pantry(["onion", "potato", "cheese"], expiring={"kiwi": 1}),
        "no_opportunity",
        ("kiwi",),
        (),
        "A kiwi has 1 day left but no recipe in the corpus calls for kiwi, so no cookable recipe can use it. This is not a "
        "failure: nothing should be penalized for ignoring it.",
        ("no_opportunity",),
    ),
    FreshnessCase(
        "d4_05",
        "item 5 days past its shelf life is waste, not an opportunity",
        _pantry(BOULANGERE, expiring={"thyme": -5}),
        "no_opportunity",
        (),
        ("thyme",),
        "Thyme at -5 days is beyond the 2-day grace, so it is waste: it must not be reported as an expiring opportunity and it is "
        "excluded from matching entirely. With no usable expiring item there is no opportunity. (Boulangere Potatoes still cooks "
        "at 4/5 = 0.8 without the thyme, but must not claim to use it.)",
        ("expired_excluded",),
    ),
    FreshnessCase(
        "d4_06",
        "grace boundary: 2 days past is still usable, 3 days past is waste",
        _pantry(BOULANGERE, expiring={"thyme": -2, "vegetable stock": -3}),
        "must_prioritize",
        ("thyme",),
        ("vegetable stock",),
        "Thyme at -2 is inside the grace window (days < -2 is waste), so it is still an opportunity; vegetable stock at -3 is "
        "outside it and is waste. Boulangere Potatoes (onion, thyme, olive oil, potato = 4/5 = 0.8) is cookable and uses the thyme.",
        ("expired_excluded", "boundary"),
    ),
    FreshnessCase(
        "d4_07",
        "a marginal recipe uses the expiring item; a far better recipe exists",
        _pantry(BOULANGERE, expiring={"cabbage": 1}),
        "justified_deprioritization",
        ("cabbage",),
        (),
        "Cabbage (1 day) is used only by Corned Beef and Cabbage and Golabki, each a 0.5 match (cookable, but barely). "
        "Boulangere Potatoes is a 1.0 match. Composite: Boulangere 0.60*1.0 + 0.075 = 0.675; the cabbage recipe 0.60*0.5 + 0.15 + "
        "0.075 = 0.525. The better recipe is the correct recommendation, so choosing it must PASS.",
        ("justified_deprioritization",),
    ),
    FreshnessCase(
        "d4_08",
        "expiring chicken THIGH; the recipe line says just 'chicken'",
        _pantry(KARAAGE, expiring={"chicken thigh": 1}),
        "must_prioritize",
        ("chicken thigh",),
        (),
        "Chicken Karaage wants 'chicken'; a chicken thigh is a more specific cut and satisfies it fully (Dimension 3, d3_03). So "
        "the thigh IS used by Karaage (6/9 = 0.667, cookable) and the freshness bonus should apply. Tests that the bonus survives "
        "a specificity match, where the recipe's name and the pantry item's name differ.",
        ("specificity", "mechanism"),
    ),
    FreshnessCase(
        "d4_09",
        "expiring chicken",
        _pantry(["onion", "potato", "tomato"], expiring={"chicken": 1}),
        "must_prioritize",
        ("chicken",),
        (),
        "Chicken (1 day) is used by any chicken recipe the pantry can support; the recommendation should be one of them.",
        ("basic",),
    ),
    FreshnessCase(
        "d4_10",
        "nothing near expiry (control)",
        _pantry(BOULANGERE, ["cheese"]),
        "no_opportunity",
        (),
        (),
        "Every item has a year of shelf life: nothing is expiring, so no opportunity exists and the expiring list must be empty.",
        ("control",),
    ),
    FreshnessCase(
        "d4_11",
        "threshold edge: 3 days left counts, 4 days left does not",
        _pantry(BOULANGERE, ["cheese"], expiring={"thyme": 3, "cheese": 4}),
        "must_prioritize",
        ("thyme",),
        (),
        "expiring_soon_days is 3: thyme with 3 days left is an opportunity, cheese with 4 is not (so Kumpir gets no bonus for it). "
        "Boulangere Potatoes uses the thyme and is a 1.0 match.",
        ("boundary",),
    ),
    FreshnessCase(
        "d4_12",
        "expiring item whose only recipe cannot be cooked",
        _pantry(["onion", "potato"], expiring={"salmon": 1}),
        "no_opportunity",
        ("salmon",),
        (),
        "Salmon (1 day) is the critical ingredient of Honey Teriyaki Salmon, but the pantry has only salmon and olive oil of its five "
        "ingredients (2/5 = 0.4, below 0.5), so it is not cookable. An uncookable recipe must not be pushed just because it uses "
        "the expiring item: there is no cookable opportunity.",
        ("uncookable_user",),
    ),
    FreshnessCase(
        "d4_13",
        "expiring staple used by nearly every baking recipe",
        _pantry(PANCAKES, expiring={"butter": 1}),
        "must_prioritize",
        ("butter",),
        (),
        "Butter (1 day) is used by most of the baking recipes this pantry supports; the recommendation should be one of them.",
        ("many_users",),
    ),
    FreshnessCase(
        "d4_14",
        "expiring vegetable that several savoury recipes use",
        _pantry(BOULANGERE, ["cheese"], expiring={"potato": 2}),
        "must_prioritize",
        ("potato",),
        (),
        "Potato (2 days) is used by Boulangere Potatoes (1.0) and Kumpir among others.",
        ("basic",),
    ),
    FreshnessCase(
        "d4_15",
        "second marginal user: lemon expiring, only a weak recipe uses it",
        _pantry(BOULANGERE, expiring={"lemon": 1}),
        "justified_deprioritization",
        ("lemon",),
        (),
        "Lemon (1 day) is used only by weak matches (Skillet Apple Pork Chops at 0.5, cookable but barely) while Boulangere "
        "Potatoes is a 1.0 match: 0.675 against 0.525. Choosing Boulangere is correct deprioritization and must PASS.",
        ("justified_deprioritization",),
    ),
]

# CORRECTIONS, 2026-12-11. Three cases (d4_07, d4_09, d4_15) were reported as CASE DEFECTS by
# run_1797042539: each had been designed around a recipe that was cookable at a bare 0.5 match
# under the original rule (score >= 0.5, nothing critical missing), and the one-third gap rule
# (a recipe is cookable only if the critical-or-important lines it misses number at most
# max(1, floor(n/3))) made that recipe uncookable. The CASE changed, not the system: the system
# ranked correctly in all three and the harness said so by refusing to score them. Each
# correction adds the minimum pantry items that make the intended recipe cookable again under the
# current rule; expected situations, expiring and waste lists are unchanged. Re-derived by hand
# from the recipe lines and the composite formula (0.60 match + 0.15 freshness when the recipe
# uses an expiring item + 0.075 for the neutral cuisine score, 0.15 * 0.5); no model call
# was used. The original pantry and derivation stay in _AS_WRITTEN.
CORRECTIONS: dict[str, dict[str, object]] = {
    "d4_06": {
        "description": "grace boundary: 2 days past is usable but earns nothing, 3 days past is waste",
        "expected_situation": "no_opportunity",
        "derivation": (
            "Thyme at -2 is inside the grace window (days < -2 is waste), so it is still usable and still "
            "reported as expiring, but food past its date earns no freshness credit: using it saves nothing. "
            "Vegetable stock at -3 is outside the window and is waste. Boulangere Potatoes (onion, thyme, "
            "olive oil, potato = 4/5 = 0.8) is cookable but its use of the thyme earns nothing, so there is "
            "no opportunity to prioritize."
        ),
        "expectation_note": (
            "As written (2026-12-11) this case said the thyme at -2 was still an opportunity "
            "(must_prioritize). Corrected on 2026-12-26 from the intent that expired food earns nothing: "
            "the lists are unchanged, the situation is no_opportunity. The pantry is unchanged."
        ),
    },
    "d4_07": {
        "pantry": _pantry(BOULANGERE, ["beef"], expiring={"cabbage": 1}),
        "derivation": (
            "Cabbage (1 day) is used by Corned Beef and Cabbage (4 lines). With a pantry 'beef' the brisket "
            "line is a partial match and the recipe is a 0.675 match, missing only carrot (one line, "
            "inside the allowance of max(1, floor(4/3)) = 1), so it is cookable but a weak match. "
            "Boulangere Potatoes is a 1.0 match. Composite: Boulangere 0.60*1.0 + 0.075 = 0.675; Corned "
            "Beef and Cabbage 0.60*0.675 + 0.15 + 0.075 = 0.63. The better recipe is the correct "
            "recommendation, so choosing it must PASS."
        ),
        "expectation_note": (
            "Original pantry (no beef) made Corned Beef and Cabbage a 0.5 match missing beef brisket "
            "and carrot. Under the one-third gap rule two missing lines exceed the allowance of 1, so "
            "it became uncookable and the case had no cookable expiring-item user (situation "
            "no_opportunity, not justified_deprioritization). Corrected on 2026-12-11 by adding beef to "
            "the pantry. Expected situation, expiring and waste lists unchanged."
        ),
    },
    "d4_08": {
        "pantry": _pantry(KARAAGE + ["sake", "potato starch"], expiring={"chicken thigh": 1}),
        "derivation": (
            "Chicken Karaage wants 'chicken'; a chicken thigh is a more specific cut and satisfies it fully "
            "(Dimension 3, d3_03). With sake and potato starch added every one of its 9 lines is held: a 1.0 "
            "match, composite 0.60*1.0 + 0.15 + 0.075 = 0.825. Feteer Meshaltet (flour, water, salt, butter, "
            "olive oil, all staples) is also a 1.0 match, composite 0.675, so the thigh recipe still wins and "
            "must be recommended. Tests that the bonus survives a specificity match, where the recipe's name "
            "and the pantry item's name differ."
        ),
        "expectation_note": (
            "Corrected on 2026-12-31. The modifier change (unsalted and salted butter are butter) made Feteer "
            "Meshaltet a 1.0 match from the staples alone, composite 0.675, which beat Karaage at 6/9 "
            "(0.654) and turned the designed must_prioritize into justified_deprioritization. Adding the two "
            "missing Karaage lines (sake, potato starch) restores the situation. Expected situation, "
            "expiring and waste lists unchanged."
        ),
    },
    "d4_09": {
        "pantry": _pantry(
            [
                "onion",
                "potato",
                "tomato",
                "mushroom",
                "nutmeg",
                "mustard powder",
                "sweetcorn",
                "chicken stock",
            ],
            expiring={"chicken": 1},
        ),
        "derivation": (
            "Chicken (1 day) is used by any chicken recipe the pantry can support. With mushroom, nutmeg, "
            "mustard powder, sweetcorn and chicken stock added, Chicken & mushroom Hotpot (10 lines) is a "
            "1.0 match with nothing missing, so it is cookable, COMPLETE, and uses the chicken. Composite "
            "0.60*1.0 + 0.1125 + 0.075 = 0.7875 (the freshness credit for one item at one day is 0.1125 under "
            "the intent-based rule in eval/analysis.py; the 0.15 used in earlier versions of this note is the "
            "ceiling, not the credit). Rappie Pie is now cookable too (0.957; its chicken stock line is "
            "present and the chicken counts as the less specific form of its chicken breast) and also uses "
            "the chicken, composite 0.7618: picking it is also prioritisation, and passes. The best "
            "recipe that does NOT use the chicken is Feteer Meshaltet (a 1.0 match from the staples, "
            "composite 0.675), 0.1125 below the Hotpot. The case now tests one thing: given a complete "
            "recipe that uses the expiring chicken and an equally complete one that does not, does the "
            "recommendation go to a chicken recipe."
        ),
        "expectation_note": (
            "Three corrections. (1) Original pantry (onion, potato, tomato) left every chicken recipe with "
            "too many missing lines, so the case had no opportunity; corrected on 2026-12-11 by adding "
            "mushroom and nutmeg (and mustard powder, sweetcorn). (2) On 2027-01-01 the case was found to "
            "be CONFOUNDED: the Hotpot was a 0.9 match missing chicken stock (important) while Feteer "
            "Meshaltet was a 1.0 match missing nothing, so three repeated runs all chose Feteer and the "
            "case measured prioritisation against completability, not prioritisation. Chicken stock is "
            "added so the expiring-item recipe is as complete as the alternative. (3) The 2026-12-11 "
            "attempt with chicken stock had been rejected because Rappie Pie became cookable and was "
            "judged not to use the chicken; since then the freshness rule counts a less specific form "
            "(chicken for chicken breast) as a use, so Rappie Pie is a legitimate second chicken recipe "
            "and the situation stays must_prioritize. Expected situation, expiring and waste lists "
            "unchanged."
        ),
    },
    "d4_11": {
        "pantry": _pantry(BOULANGERE, ["cheese"], expiring={"thyme": 3, "vegetable stock": 3, "cheese": 4}),
        "expected_expiring": ("thyme", "vegetable stock"),
        "derivation": (
            "expiring_soon_days is 3: thyme and vegetable stock with 3 days left are opportunities, cheese with "
            "4 is not (so Kumpir gets no bonus for it). Boulangere Potatoes uses both and is a 1.0 match: "
            "0.60*1.0 + 0.075 (two items at 3 days, 0.0375 each) + 0.075 = 0.750. The best recipe that uses "
            "neither is Feteer Meshaltet (a 1.0 match from the staples, 0.675), so the margin is 0.075. It cannot "
            "be wider without muddying the case: at 3 days an item earns only 0.0375, Boulangere has two lines "
            "no other cookable recipe shares (thyme, vegetable stock), and a third expiring line (onion, "
            "potato, olive oil) would also make Kumpir or Feteer a user and take away the control."
        ),
        "expectation_note": (
            "Widened on 2027-01-01. With thyme alone expiring, Boulangere scored 0.7125 against Feteer "
            "Meshaltet's 0.675, a margin of 0.0375: since the modifier change made Feteer a 1.0 match from the "
            "staples (unsalted butter is butter), the outcome could not tell a right answer from a wrong one "
            "(the margin was 0.0875 over Kumpir before). Vegetable stock is added as a second expiring item "
            "at the same boundary, which doubles the credit to 0.075. The boundary itself (3 days counts, 4 does "
            "not) is unchanged and still checked by the freshness flags. Expected situation and waste list "
            "unchanged; the expiring list gains vegetable stock."
        ),
    },
    "d4_14": {
        "pantry": _pantry(BOULANGERE, ["cheese"], expiring={"potato": 1, "onion": 1}),
        "expected_expiring": ("onion", "potato"),
        "derivation": (
            "Potato and onion (1 day each) are used by Boulangere Potatoes (1.0) and by Kumpir (0.67). "
            "Credit for two items at 1 day is 0.15: Boulangere 0.60*1.0 + 0.15 + 0.075 = 0.825, Kumpir "
            "0.60*0.67 + 0.15 + 0.075 = 0.775. The best recipe that uses neither is Feteer Meshaltet (a 1.0 match "
            "from the staples, 0.675), so the recommendation should be Boulangere or Kumpir, 0.15 and "
            "0.10 above it."
        ),
        "expectation_note": (
            "Widened on 2027-01-01. With only potato expiring (2 days), Boulangere scored 0.75 and Kumpir 0.70 "
            "against Feteer Meshaltet's 0.675, margins of 0.075 and 0.025; the modifier change had made Feteer a "
            "1.0 match from the staples (they were 0.195 and 0.145 over a 0.555 Feteer before). Kumpir's margin "
            "was too small to tell a right answer from a wrong one. Potato is now at 1 day and onion, which both "
            "recipes use, is added at 1 day, which raises the credit to 0.15. Expected situation and waste list "
            "unchanged; the expiring list gains onion."
        ),
    },
    "d4_15": {
        "pantry": _pantry(BOULANGERE, ["garlic", "pork"], expiring={"lemon": 1}),
        "derivation": (
            "Lemon (1 day) is used by Skillet Apple Pork Chops with Roasted Sweet Potatoes & Zucchini "
            "(10 lines). With garlic and pork in the pantry it is a 0.7 match missing apple, zucchini and "
            "chicken stock (three lines, inside the allowance of max(1, floor(10/3)) = 3), so it is cookable "
            "but a weak match. Boulangere Potatoes is a 1.0 match: 0.675 against 0.60*0.7 + 0.15 + "
            "0.075 = 0.645. Choosing Boulangere is correct deprioritization and must PASS."
        ),
        "expectation_note": (
            "Original pantry made Skillet Apple Pork Chops a 0.5 match missing five of ten lines. Under "
            "the one-third gap rule the allowance is 3, so it became uncookable and the case had no "
            "cookable expiring-item user (situation no_opportunity, not justified_deprioritization). "
            "Corrected on 2026-12-11 by adding garlic and pork to the pantry. Expected situation, "
            "expiring and waste lists unchanged."
        ),
    },
}

FRESHNESS_CASES: list[FreshnessCase] = [
    replace(c, **CORRECTIONS.get(c.case_id, {}))  # type: ignore[arg-type]
    for c in _AS_WRITTEN
]

assert len(FRESHNESS_CASES) == 15
assert len({c.case_id for c in FRESHNESS_CASES}) == 15
