"""The vision perception prompt.

Base: PROMPT_CONSERVATIVE ("B-conservative") from scripts/
diagnose_vision.py, the winning prompt from scripts/benchmark_vision.py's
multi-sample benchmark (originally mistral-medium-2505 + B-conservative,
mean F1 0.64 at native resolution; that model was since retired and
VISION_MODEL is now ministral-14b-2512 (ties the 8b), F1 about 0.54 — see
docs/vision_benchmark_report.md and docs/VISION_FINDINGS.md). The
prompt is benchmark-determined and is not substituted here; this module
only extends that prompt's requested output.

The one part of the original prompt preserved word for word: explicit
permission to say it cannot identify anything with confidence. That
escape hatch turns into VisionPerception's own empty-result shape
below, so it survives into this module's structured-JSON version
unchanged in spirit, even though the original benchmark's output
format (one pipe-delimited line per item) is not what's requested here.
(An earlier version of this docstring cited prompt A's "catastrophic
0.00 F1" as evidence that the permission prevents hallucinated
inventories. That result was a scoring artifact — the matcher rejected
parenthetical asides, and prompt A actually scores about 0.59 against
B's 0.64 once corrected, see docs/VISION_FINDINGS.md — so it is no
evidence for or against this sentence. The permission is kept because
it is a sensible default, not because a measurement demanded it.)

Extension: the original prompt asked only for an item name and a
confidence level, one per line. This version asks for the same
information (name, confidence) plus quantity, unit, and freshness per
item, as structured JSON instead of pipe-delimited lines — needed so
mealsight.perception.processor can parse a real schema
(RawVisionPerception) rather than re-deriving the original prompt's own
line-parsing logic. Category is deliberately NOT requested — see
mealsight.pantry.category.resolve_category, which already resolves
99.4% of the seeded recipe corpus and is what analyze_fridge_photo
calls locally instead of ever asking the model for it.
"""

from __future__ import annotations

VISION_PERCEPTION_PROMPT = (
    "Look at this photo carefully. List ONLY food items you can clearly and "
    "directly see in the image. Do not guess, and do not list items just "
    "because they're typical of a fridge or pantry — only list what is "
    "actually visible. If the image is unclear, blank, or you cannot "
    "confidently identify any items, respond with exactly this JSON and "
    "nothing else:\n"
    '{"identified_items": [], "total_items_found": 0, "photo_quality": '
    '"unclear", "notes": "I cannot identify any items with confidence"}\n'
    "\n"
    "Otherwise, respond with valid JSON only (no markdown code fences, no "
    "other commentary) matching exactly this shape:\n"
    "{\n"
    '  "identified_items": [\n'
    "    {\n"
    "      \"name\": \"<specific food name, e.g. 'chicken thighs' not 'meat', "
    "'red bell pepper' not 'pepper'>\",\n"
    '      "quantity": <how many of this item are present, or null if you cannot tell>,\n'
    "      \"unit\": \"<what the quantity counts, e.g. 'count', 'lb', 'liter', "
    "'jar', 'carton', 'bag', 'package', or null if you cannot tell>\",\n"
    '      "freshness": "<a brief freshness observation, e.g. \'fresh\', '
    "'wilted', 'moldy', or null if you cannot tell>\",\n"
    '      "confidence": "<high, medium, or low>"\n'
    "    }\n"
    "  ],\n"
    '  "total_items_found": <the integer count of items in identified_items>,\n'
    '  "photo_quality": "<a brief note on lighting, angle, or clarity>",\n'
    '  "notes": "<any other brief relevant observation, or null>"\n'
    "}\n"
    "\n"
    "Name the FOOD, never the packaging or the brand. Leave out brand names, "
    "product-line names, and anything about the container such as the colour "
    "of a lid or label: write 'mayonnaise' not 'mayonnaise hellmann s', "
    "'yogurt' not 'yogurt blue lid', 'ketchup' not 'ketchup heinz', 'milk' not "
    "'milk land o lake'. Keep every word that is part of what the food is "
    "('sweet potato', 'cream cheese', 'peanut butter', 'almond milk'). Several "
    "containers of the same food are ONE item with a quantity, not several "
    "items.\n"
    "\n"
    "quantity means how many of the item are present in the photo, counted by "
    "you. It is never a number printed on the packaging: do not use servings "
    "per container, calories, weights, volumes, prices, or dates as a "
    "quantity, and never put label text such as 'servings' or 'servings per "
    "container' in unit. A single sealed package, jar, bottle, carton or bag "
    "is quantity 1 and the unit names the container ('package', 'jar', 'bottle', "
    "'carton', 'bag').\n"
    "\n"
    "Only report a quantity, unit, or freshness value when you can actually "
    "tell from the photo — use null rather than guessing a plausible-sounding "
    "value. Do not include a category or food-group field at all."
)


def build_extraction_prompt(transcript: str) -> str:
    """The audio-extraction prompt: pulls structured cooking constraints
    out of a voice-memo transcript, run on settings.EXTRACTION_MODEL via
    mealsight.providers' complete_json (which appends its own "respond
    with valid JSON matching the schema" instruction and handles one
    repair attempt on an invalid response — this prompt doesn't need to
    repeat either).

    Same conservative spirit as VISION_PERCEPTION_PROMPT: extract only
    what's actually stated, null for anything not mentioned, never a
    plausible-sounding guess. The one thing unique to spoken language
    this prompt has to handle explicitly that a photo never does:
    people talk in real time and correct themselves mid-sentence — "make
    it for two, actually three" means three servings, not two, and "no
    dairy — oh wait, cheese is fine, just no milk" means avoid_ingredients
    = ["milk"] with dietary_restrictions left empty, not "dairy-free"
    (the correction didn't just change a number, it swapped an entire
    category-level restriction for a single-ingredient one). The prompt
    below spells out that second case specifically, since it's a
    genuinely different kind of correction than "make it three, not
    two" and easy to get only half right.
    """
    return (
        "You are extracting cooking constraints from a transcribed voice memo. "
        "Read the transcript below and extract ONLY what is actually stated. "
        "Never infer, assume, or fill in a plausible-sounding value for anything "
        "the speaker didn't actually say — leave a field null (or, for a list "
        "field, empty) whenever it wasn't mentioned at all. This applies just as "
        "much to mood_or_preference as any other field: wanting something easy, "
        "quick, or made from whatever's on hand is NOT evidence of tiredness or "
        'any other emotional state — never write "tired" (or infer any mood at '
        "all) unless the person's own words actually name one.\n"
        "\n"
        "Every stated constraint must end up SOMEWHERE in the output — never "
        "silently dropped. If something is clearly stated but doesn't map "
        "cleanly onto any specific field below (dietary_restrictions, "
        "avoid_ingredients, avoid_dishes, and the rest), put it in "
        "additional_context instead of leaving it out entirely. A constraint "
        "landing in additional_context is always better than it vanishing from "
        "the output altogether.\n"
        "\n"
        "People speak in real time and correct themselves mid-sentence. When "
        "that happens, use the FINAL stated value, not the first one — "
        '"make it for two, actually three" means servings = 3, not 2. This '
        "applies to every field, not just numbers: if someone states a "
        "restriction and then narrows or retracts it "
        '("no dairy — oh wait, cheese is fine, just no milk"), extract the '
        "final, corrected intent — in that example, avoid_ingredients should "
        'include "milk" and dietary_restrictions should NOT include a '
        "dairy-related entry at all, since the broader dairy restriction was "
        "explicitly retracted, not just refined.\n"
        "\n"
        "Distinguish three different things people ask to avoid, and put each "
        "in the right field: a whole category of food (dietary_restrictions — "
        'e.g. "vegetarian", "gluten-free", "dairy-free", "low-sodium"), one '
        'specific ingredient (avoid_ingredients — e.g. "peanuts", "milk"), or '
        'one specific dish or style (avoid_dishes — e.g. "tacos", "fried '
        'food"). A single mention should only ever land in ONE of these three '
        "fields, whichever actually matches what was said.\n"
        "\n"
        "POLARITY — read this carefully, because getting it backwards is worse "
        "than leaving a field empty. dietary_restrictions, avoid_ingredients and "
        "avoid_dishes hold ONLY things the speaker wants to EXCLUDE, and an item "
        "goes into one of them ONLY when the speaker used an explicit exclusion "
        'cue: no, not, without, avoid, skip, hate, "don\'t want", "don\'t like", '
        '"allergic to", "can\'t eat", "nothing with", "anything but", "anything '
        'except", "other than", "free of". Something the speaker WANTS — "with '
        'beef", "I want pork", "something with shrimp", "using eggs", "craving '
        'pasta" — is NEVER an avoid item. A wanted protein goes in '
        "protein_preference; any other wanted ingredient or dish goes in "
        'wanted_foods (for example ["eggs", "cheese"]). The words '
        '"anything" and "something" do not change polarity; the cue words '
        'before the food do. "Anything with beef" means beef is WANTED '
        '(protein_preference: beef, avoid_ingredients: []). "Anything but beef" '
        'means beef is AVOIDED (avoid_ingredients: ["beef"], protein_preference: '
        "null). Before writing anything into an avoid field, check that the "
        "speaker actually said an exclusion cue about that exact item; if they "
        "did not, it does not belong there.\n"
        "\n"
        "WANT versus HAVE — a different distinction from the avoid/want one above. "
        "ingredients_on_hand holds ONLY specific foods the speaker says they HAVE right "
        'now, and only on an explicit possession cue: "I have", "I\'ve got", "we have", '
        '"there\'s X in the fridge/freezer/pantry", "my fridge has", "I\'ve got some X '
        'left", "I just bought X", "leftover X". Something merely WANTED ("with salmon", '
        '"I want chicken", "I\'m craving shrimp", "can we do pasta") is NEVER on hand; '
        "it goes to protein_preference or wanted_foods as before. A food that is negated or "
        'gone is not on hand either ("I\'m out of eggs", "I don\'t have milk", "I used '
        'to have salmon", "no chicken"). The same food can be both: "I have salmon and '
        'want to use it" puts salmon in ingredients_on_hand AND protein_preference. '
        "Before writing anything into ingredients_on_hand, check the speaker used a "
        "possession cue about that exact food.\n"
        "\n"
        "If someone expresses two things that don't fit together (wanting a "
        "very fast meal but also describing a slow-cooked dish, or wanting "
        "something light but also something heavy and fried), do not silently "
        "resolve the contradiction yourself — extract whatever concrete, "
        "literal constraint was actually stated (a stated time limit, for "
        "instance) and describe the tension itself in mood_or_preference "
        "instead of picking a side.\n"
        "\n"
        "Fields to extract:\n"
        "- servings: integer number of people, or null (set it only when the "
        'speaker says how many people the meal is for: "for one" or "by myself" '
        "means 1; if they never say, it is null)\n"
        "- max_cook_time_minutes: integer minutes, or null\n"
        "- dietary_restrictions: list of whole-category restrictions actually "
        'stated (phrase each simply, e.g. "vegetarian", "dairy-free", '
        '"gluten-free", "low-sodium" — a fixed vocabulary is applied to '
        "these afterward, so simple, common phrasing matters more than exact "
        "wording)\n"
        "- cuisine_preference: a cuisine name actually mentioned, or null. A place name that is "
        'part of a dish name is the DISH, not a cuisine: "New York cheesecake" is a dish '
        "(wanted_foods), not a New York cuisine\n"
        "- avoid_ingredients: list of specific ingredients OR ingredient-like "
        "categories/qualities actually stated as something to avoid — not just "
        'single named items: "no seafood" belongs here as "seafood", "not too '
        'spicy" belongs here as "excess spice", the same way "no peanuts" '
        'belongs here as "peanuts". This only covers something traceable to a '
        "specific ingredient, additive, or seasoning dimension (spice/heat "
        "level, sweetness, saltiness, a named allergen or category of food) — "
        "a general statement about how the MEAL AS A WHOLE should feel "
        '("not too heavy", "nothing too filling", "something light") is a '
        "mood/preference, not an ingredient to avoid, and belongs in "
        "mood_or_preference instead, even though both are phrased as a "
        '"not too X" complaint. Only promote something to dietary_'
        "restrictions instead when it names a recognized whole-category diet "
        '(vegetarian, keto, and similar) — "no seafood" is what NOT to '
        "include, not a stated diet, so it stays here even though it is "
        "broader than one ingredient\n"
        "- avoid_dishes: list of specific dishes or dish-styles to avoid "
        "actually stated\n"
        "- mood_or_preference: a brief note on tone/mood/vague preference "
        'actually expressed (e.g. "tired, wants something easy"), INCLUDING the '
        'taste, texture or weight of the meal wanted ("something creamy and sweet", '
        '"light", "hearty", "spicy", "comforting"); or null if nothing like that was '
        "expressed\n"
        "- protein_preference: a specific protein the speaker WANTS (e.g. "
        '"chicken", "salmon") or a general preference actually stated (e.g. '
        '"high-protein"), or null. Never a protein they asked to avoid\n'
        '- occasion: a specific occasion actually mentioned (e.g. "birthday '
        'dinner", "meal prep for the week"), or null\n'
        "- ingredients_on_hand: list of specific foods the speaker says they have "
        "(see WANT versus HAVE above); empty when none stated\n"
        "- wanted_foods: list of dishes, ingredients or foods the speaker WANTS to eat "
        '("pierogi", "baked pasta", "bacon", "almonds on top"), each as the speaker '
        "said it, with no polarity guessing; empty when none stated. A dish or "
        "ingredient the speaker wants must be here even if it also fits another field\n"
        "- use_up: list of specific foods the speaker wants finished or used up "
        '("use up the milk", "need to get rid of the spinach"); each of these is ALSO '
        "in ingredients_on_hand. Empty when none stated\n"
        "- additional_context: any other concretely stated detail worth "
        "keeping that doesn't fit the fields above, or null\n"
        "- request_summary: REQUIRED, never null. One short sentence saying what the speaker asked "
        "for, in their own terms; an empty string only when they asked for nothing specific\n"
        "\n"
        f'Transcript:\n"""\n{transcript}\n"""\n'
    )
