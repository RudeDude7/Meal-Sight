"""Density for the common volumetric ingredients, so a recipe's "1/2 cup" can become grams.

WHAT IS HERE AND WHY. Recipes in the corpus measure by volume (cup, tbsp, tsp) on 769 lines; a pantry holds a
jar by weight. Going from one to the other needs the ingredient's density, which nutrition_reference
(per 100 g) does not carry. This table is that data, kept small on purpose.

HOW INGREDIENTS WERE CHOSEN. By frequency among the corpus's volumetric lines (the most common first), keeping
only those where a figure is well established: USDA household measures and the King Arthur ingredient weight
chart. Left out on purpose, so they come back as "cannot convert" and not as a number:
  - ingredients whose sources disagree materially (cornstarch 112 vs 128 g per cup, baking soda, greek
    yogurt),
  - names that mean different things (ginger: fresh or ground; stock cubes vs stock; sea salt by grain),
  - anything whose density depends on preparation (chopped onion, minced garlic, packed herbs).
The long tail (205 distinct ingredients, most used once) is not covered, and does not need to be: an
ingredient without a figure is reported to the user, not guessed.

Since then mealsight.pantry.volume_weights holds a second, SOURCED table (every row read from the King Arthur
chart or USDA by scripts/build_volume_weights.py, with its wording): it weighs what this one leaves out, such
as baking soda or butter by another name, and marks a row "typical" where the two sources disagree. This table
is the exact conversion; that one is what nutrition and the cook fall back on.

UNITS. Stored as grams per millilitre. Bulk ingredients are written as grams per US cup (the unit the figures
come in), spices as grams per teaspoon. Accuracy is that of a kitchen measure: a few percent.
"""

from __future__ import annotations

from collections.abc import Mapping

from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical

_CUP_ML = 236.5882365
_TSP_ML = 4.92892159375


def _cup(grams: float) -> float:
    return grams / _CUP_ML


def _tsp(grams: float) -> float:
    return grams / _TSP_ML


# Keys are canonical ingredient names (normalize_ingredient, then the synonym table).
DENSITY_G_PER_ML: dict[str, float] = {
    # Liquids.
    "water": _cup(237),
    "milk": _cup(245),
    "double cream": _cup(238),
    "heavy cream": _cup(238),
    "single cream": _cup(240),
    "coconut milk": _cup(226),
    "chicken stock": _cup(240),
    "beef stock": _cup(240),
    "vegetable stock": _cup(240),
    "white wine": _cup(236),
    "dry white wine": _cup(236),
    "red wine": _cup(236),
    "lemon juice": _cup(244),
    "lime juice": _cup(246),
    "vinegar": _cup(239),
    "white vinegar": _cup(239),
    "soy sauce": _cup(255),
    "olive oil": _cup(216),
    "vegetable oil": _cup(218),
    "sunflower oil": _cup(218),
    "canola oil": _cup(218),
    "sesame seed oil": _cup(218),
    "oil": _cup(218),
    "honey": _cup(339),
    "maple syrup": _cup(322),
    # Dairy and spreads.
    "butter": _cup(227),
    "sour cream": _cup(230),
    "yogurt": _cup(245),
    "cream cheese": _cup(232),
    "peanut butter": _cup(258),
    "mayonnaise": _cup(220),
    "parmesan": _cup(100),  # grated
    "tomato sauce": _cup(245),
    "tomato paste": _cup(262),
    # Dry goods.
    "sugar": _cup(200),
    "brown sugar": _cup(213),  # packed
    "powdered sugar": _cup(120),
    "all purpose flour": _cup(120),
    "bread flour": _cup(127),
    "cocoa powder": _cup(86),
    "rice": _cup(185),  # uncooked long grain
    "salt": _tsp(6.0),  # table salt
    # Ground spices (USDA grams per teaspoon).
    "cumin": _tsp(2.1),
    "paprika": _tsp(2.3),
    "cinnamon": _tsp(2.6),
    "turmeric": _tsp(3.0),
    "chili powder": _tsp(2.7),
    "garlic powder": _tsp(3.1),
    "onion powder": _tsp(2.4),
    "cayenne pepper": _tsp(1.8),
    "allspice": _tsp(1.9),
    "black pepper": _tsp(2.1),
    "pepper": _tsp(2.1),
    "nutmeg": _tsp(2.2),
    "curry powder": _tsp(2.0),
    "vanilla extract": _tsp(4.2),
}


def density_g_per_ml(name: str, synonyms: Mapping[str, str]) -> float | None:
    """Grams per millilitre for an ingredient (any spelling), or None when no figure is held for it."""
    return DENSITY_G_PER_ML.get(resolve_canonical(normalize_ingredient(name), synonyms))
