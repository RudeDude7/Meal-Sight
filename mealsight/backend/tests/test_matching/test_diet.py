import pytest

from mealsight.matching.diet import (
    INGREDIENT_ENFORCED,
    PARTIAL,
    TAG_BACKED,
    UNENFORCED,
    describe_enforcement,
    ingredient_violations,
    split_restrictions,
    violated_ingredient_restrictions,
)
from mealsight.perception.dietary import DIETARY_RESTRICTION_VOCABULARY


def test_every_vocabulary_restriction_is_in_exactly_one_group() -> None:
    groups = [
        TAG_BACKED,
        frozenset(INGREDIENT_ENFORCED),
        frozenset(UNENFORCED),
    ]
    assert frozenset().union(*groups) == DIETARY_RESTRICTION_VOCABULARY
    assert sum(len(g) for g in groups) == len(DIETARY_RESTRICTION_VOCABULARY)


def test_the_five_tag_backed_restrictions_are_exactly_the_corpus_tags() -> None:
    assert {"vegetarian", "vegan", "dairy-free", "gluten-free", "nut-free"} == TAG_BACKED


def test_only_tag_backed_restrictions_become_search_filters() -> None:
    split = split_restrictions(["vegan", "gluten-free", "peanut-free", "halal", "keto", "paleo"])
    assert split.tag_filters == ["vegan", "gluten_free"]
    assert split.ingredient == ["peanut-free", "halal"]
    assert split.unenforced == ["keto", "paleo"]


def test_an_unclassified_restriction_is_disclosed_never_a_tag_filter() -> None:
    split = split_restrictions(["carnivore"])
    assert split.tag_filters == [] and split.unenforced == ["carnivore"]


@pytest.mark.parametrize(
    ("restriction", "ingredients", "violates"),
    [
        ("peanut-free", ["Peanut Butter", "onion"], True),
        ("peanut-free", ["almond", "onion"], False),  # tree nut is not a peanut
        ("shellfish-free", ["King Prawns"], True),
        ("shellfish-free", ["salmon"], False),
        ("soy-free", ["soy sauce"], True),
        ("soy-free", ["Tofu"], True),
        ("egg-free", ["Eggs"], True),
        ("egg-free", ["eggplant", "Mayonnaise"], True),  # mayonnaise contains egg
        ("egg-free", ["eggplant"], False),
        ("pescatarian", ["chicken stock", "carrot"], True),  # stock is made from the meat
        ("pescatarian", ["salmon", "prawns", "rice"], False),  # fish and shellfish are allowed
        ("pescatarian", ["beef mince"], True),
        ("halal", ["bacon"], True),
        ("halal", ["white wine"], True),
        ("halal", ["red wine vinegar"], False),  # vinegar is not alcohol
        ("kosher", ["pork belly"], True),
        ("kosher", ["prawns"], True),
        ("kosher", ["chicken", "butter"], True),  # meat with dairy
        ("kosher", ["beef", "onion"], False),
        ("kosher", ["cheese", "pasta"], False),
    ],
)
def test_ingredient_enforcement(restriction: str, ingredients: list[str], violates: bool) -> None:
    assert bool(ingredient_violations(restriction, ingredients)) is violates


def test_violation_reason_names_the_offending_ingredient() -> None:
    assert violated_ingredient_restrictions(["peanut-free"], ["Peanut Butter"]) == [
        "peanut-free: peanut (Peanut Butter)"
    ]


def test_partial_checks_say_what_they_do_not_cover() -> None:
    assert {"halal", "kosher"} == PARTIAL
    assert "certification" in describe_enforcement("halal")
    assert "certification" in describe_enforcement("kosher")


def test_unenforced_restrictions_are_declared_as_such() -> None:
    for restriction in ("low-sodium", "low-fat", "low-carb", "keto", "paleo"):
        assert describe_enforcement(restriction).startswith(f"{restriction}: NOT enforced")


# --- plant-based foods named after dairy (found 2026-12-27) ---
#
# "Almond milk", "coconut cream", "peanut butter" and "butter beans" contain the dairy words and no
# dairy. The lexicon read them as dairy, so a dairy-free user lost every milk substitute and 12 recipes were
# denied a dairy_free tag they earn. One exemption in mealsight.matching.avoid decides it for every caller.

PLANT_FOODS = [
    "almond milk",
    "oat milk",
    "soya milk",
    "soy milk",
    "coconut milk",
    "coconut cream",
    "cashew cream",
    "peanut butter",
    "almond butter",
    "cocoa butter",
    "butter beans",
    "vegan butter",
    "cream of tartar",
    "coconut yoghurt",
    "dairy free cheese",
]
REAL_DAIRY = [
    "milk",
    "butter",
    "double cream",
    "ice cream",
    "cream cheese",
    "buttermilk",
    "whole milk",
    "milk chocolate with almonds",  # the qualifier comes after the dairy word: still milk
    "parmesan cheese",
]


@pytest.mark.parametrize("name", PLANT_FOODS)
@pytest.mark.parametrize("restriction", ["dairy-free", "vegan"])
def test_a_plant_based_food_named_after_dairy_is_not_dairy(restriction: str, name: str) -> None:
    assert ingredient_violations(restriction, [name]) == []


@pytest.mark.parametrize("name", REAL_DAIRY)
@pytest.mark.parametrize("restriction", ["dairy-free", "vegan"])
def test_real_dairy_is_still_dairy(restriction: str, name: str) -> None:
    assert ingredient_violations(restriction, [name]) != []


@pytest.mark.parametrize(
    "name", ["almond milk", "cashew cream", "peanut butter", "almond butter", "hazelnut milk"]
)
def test_a_plant_milk_made_of_nuts_is_still_a_nut(name: str) -> None:
    """Not dairy does not mean safe: nut-free is its own question and is unchanged."""
    assert ingredient_violations("nut-free", [name]) != []


@pytest.mark.parametrize("name", ["oat milk", "soya milk", "coconut milk", "coconut cream"])
def test_the_other_plant_milks_are_safe_for_nut_free(name: str) -> None:
    assert ingredient_violations("nut-free", [name]) == []


def test_the_dairy_avoid_term_and_the_kosher_mix_agree_with_the_tags() -> None:
    from mealsight.matching.avoid import ingredient_hits

    assert ingredient_hits(["dairy"], ["coconut milk", "peanut butter"]) == []
    assert ingredient_hits(["dairy"], ["coconut milk", "double cream"]) == ["dairy"]
    # chicken in coconut milk is not meat with dairy
    assert ingredient_violations("kosher", ["chicken thighs", "coconut milk"]) == []
    assert ingredient_violations("kosher", ["chicken thighs", "double cream"]) != []


# --- known-ambiguous ingredients suppress a tag (decided 2026-12-27) ---------------------------------------
from mealsight.matching.diet import derive_dietary_tags, suppression_reasons  # noqa: E402


@pytest.mark.parametrize(
    ("ingredient", "suppressed", "kept"),
    [
        ("chocolate chips", {"dairy_free", "vegan"}, {"vegetarian", "gluten_free"}),
        ("naan bread", {"dairy_free", "vegan"}, {"vegetarian"}),
        ("flour tortilla", {"dairy_free", "vegan", "vegetarian"}, {"nut_free"}),
        ("puff pastry", {"dairy_free", "vegan"}, {"vegetarian"}),  # puff is butter or shortening, not lard
        ("pie crust", {"dairy_free", "vegan", "vegetarian"}, {"nut_free"}),
        ("shortcrust pastry", {"dairy_free", "vegan", "vegetarian"}, {"nut_free"}),
        ("vegetable stock cube", {"dairy_free", "gluten_free"}, {"vegetarian", "vegan"}),
        ("chicken stock cube", {"dairy_free", "gluten_free"}, {"nut_free"}),
        ("beef bouillon", {"dairy_free", "gluten_free"}, set()),
        ("stock powder", {"dairy_free", "gluten_free"}, {"vegetarian", "vegan"}),
        ("gravy granules", {"dairy_free", "gluten_free"}, {"vegetarian", "vegan"}),
        ("beef gravy", {"dairy_free", "gluten_free"}, set()),
        ("white wine", {"vegan"}, {"vegetarian", "dairy_free", "gluten_free"}),
        ("thai green curry paste", {"vegetarian", "vegan"}, {"dairy_free"}),
        ("sherry", {"vegan"}, {"vegetarian"}),
        ("lager", {"vegan"}, {"vegetarian"}),
        ("cider", {"vegan"}, {"vegetarian"}),
        ("prosecco", {"vegan"}, {"vegetarian"}),
        ("digestive biscuits", {"dairy_free", "vegan"}, {"vegetarian"}),
        ("barbeque sauce", {"gluten_free"}, {"vegan", "dairy_free"}),
    ],
)
def test_a_known_ambiguous_ingredient_withholds_exactly_its_scoped_tags(
    ingredient: str, suppressed: set[str], kept: set[str]
) -> None:
    tags = set(derive_dietary_tags([ingredient]))
    assert not (suppressed & tags), (ingredient, suppressed & tags)
    assert kept <= tags, (ingredient, kept - tags)


@pytest.mark.parametrize(
    "name",
    [
        "cocoa powder",  # the compliant form dominates: not listed
        "rice noodles",
        "sugar snap peas",
        "coco sugar",
        "red wine vinegar",
        "bread flour",
        "rolled oats",
        "plain flour",
        "custard powder",
        # removed from the list 2026-12-27: usually compliant, so the tag stays
        "bread",
        "wholegrain bread",
        "breadcrumbs",
        "baguette",
        "pita bread",
        "sesame seed burger buns",
        "english muffins",
        "filo pastry",
        "spaghetti",
        "lasagne sheets",
        "macaroni",
        "caster sugar",
        "icing sugar",
        # narrowed 2026-12-27: distillation leaves no fining agents behind
        "brandy",
        "dark rum",
        "whisky",
        "vodka",
        "gin",
        "tequila",
        "amaretto liqueur",
        # corn tortillas are masa, water and lime; an unspecified tortilla is not known to be flour
        "corn tortillas",
        "tortillas",
        # stock is scoped by FORM: plain stock may be homemade
        "chicken stock",
        "beef stock",
        "vegetable stock",
    ],
)
def test_where_the_compliant_form_dominates_nothing_is_suppressed(name: str) -> None:
    for restriction in ("vegetarian", "vegan", "dairy-free", "gluten-free"):
        assert suppression_reasons(restriction, [name]) == [], (restriction, name)


def test_stock_is_suppressed_by_form_not_flavour() -> None:
    """Cubes, bouillon, powder and gravy are processed whatever the flavour; plain stock may be homemade."""
    for processed in (
        "chicken stock cube",
        "vegetable stock cube",
        "beef bouillon",
        "stock granules",
        "onion gravy",
    ):
        assert suppression_reasons("gluten-free", [processed]), processed
        assert suppression_reasons("dairy-free", [processed]), processed
    for plain in ("chicken stock", "vegetable stock", "beef stock", "fish stock"):
        assert suppression_reasons("gluten-free", [plain]) == [], plain
        assert suppression_reasons("dairy-free", [plain]) == [], plain


def test_a_vegan_lasagna_keeps_its_vegan_tag() -> None:
    """The recipe that showed the pasta row was wrong: dried pasta is usually vegan."""
    assert "vegan" in derive_dietary_tags(
        ["lasagne sheets", "tomato", "olive oil", "soya milk", "vegan butter"]
    )


def test_an_ingredient_that_states_its_own_compliance_is_not_suppressed() -> None:
    assert "vegan" in derive_dietary_tags(["vegan chocolate chips"])
    assert "dairy_free" in derive_dietary_tags(["dairy free chocolate"])
    assert "gluten_free" in derive_dietary_tags(["gluten free stock cube"])
    assert "dairy_free" not in derive_dietary_tags(["gluten free stock cube"])  # it said gluten, not dairy


def test_suppression_is_not_a_violation_so_nothing_is_called_a_conflict() -> None:
    """A photographed naan is not reported as conflicting with a vegan restriction: nobody knows it does."""
    assert ingredient_violations("vegan", ["naan bread", "white wine", "stock cube"]) == []
    assert suppression_reasons("vegan", ["naan bread"])[0].startswith("naan (naan bread): not verifiable")


def test_an_unknown_ingredient_still_blocks_nothing() -> None:
    assert {"vegan", "dairy_free"} <= set(derive_dietary_tags(["Some Completely Unknown Ingredient"]))


def test_custard_powder_is_not_dairy_but_custard_is() -> None:
    """Found 2026-12-27: the word "custard" made the (usually dairy-free) powder dairy."""
    assert ingredient_violations("dairy-free", ["custard powder"]) == []
    assert ingredient_violations("dairy-free", ["custard"]) != []


def test_parmigiano_reggiano_is_never_vegetarian_but_generic_parmesan_keeps_the_convention() -> None:
    """The DOP cheese always uses animal rennet; generic parmesan may be either (recorded 2026-12-26)."""
    assert "vegetarian" not in derive_dietary_tags(["Parmigiano-Reggiano"])
    assert "vegetarian" not in derive_dietary_tags(["parmigiano reggiano cheese"])
    assert "vegetarian" in derive_dietary_tags(["parmesan"])
    assert "vegetarian" in derive_dietary_tags(["parmesan cheese"])
    # and as cheese it is dairy, so neither vegan nor dairy-free
    assert {"vegan", "dairy_free"}.isdisjoint(derive_dietary_tags(["Parmigiano-Reggiano"]))


def test_only_flour_tortillas_can_hold_lard_corn_tortillas_are_masa() -> None:
    """Narrowed 2026-12-27: Chickpea Fajitas (corn tortillas) keeps its vegetarian tag."""
    assert "vegetarian" not in derive_dietary_tags(["flour tortilla"])
    assert "vegetarian" in derive_dietary_tags(["corn tortillas", "chickpeas"])
    assert "vegan" in derive_dietary_tags(["corn tortillas", "chickpeas"])
    assert "vegetarian" in derive_dietary_tags(["tortillas"])  # form not stated: not known to be flour


def test_wine_follows_each_communitys_own_convention_vegan_cares_vegetarian_does_not() -> None:
    """Vegan standards care about fining ("vegan wine" is a marketed category); vegetarian ones generally
    do not. The same structure as rennet cheese staying vegetarian and bone-char sugar staying vegan."""
    for drink in ("white wine", "red wine", "dry white wine", "sherry", "beer", "cider", "champagne"):
        tags = set(derive_dietary_tags([drink]))
        assert "vegetarian" in tags, drink
        assert "vegan" not in tags, drink


def test_distilled_spirits_are_not_fined_so_they_suppress_nothing() -> None:
    for spirit in ("brandy", "dark rum", "whisky", "vodka", "gin", "tequila", "cognac"):
        assert {"vegetarian", "vegan"} <= set(derive_dietary_tags([spirit])), spirit
    # but a spirit is still alcohol for halal: that rule is unchanged
    assert ingredient_violations("halal", ["dark rum"]) != []


def test_lard_is_the_shortcrust_and_pie_crust_tradition_not_puff_pastrys() -> None:
    """Narrowed 2026-12-27: Tarte Tatin keeps vegetarian; a shortcrust pie does not."""
    assert "vegetarian" in derive_dietary_tags(["puff pastry", "apples", "butter", "sugar"])
    assert "vegetarian" not in derive_dietary_tags(["shortcrust pastry", "pumpkin", "sugar"])
    assert {"dairy_free", "vegan"}.isdisjoint(derive_dietary_tags(["puff pastry"]))
