"""Factual reasoning dimensions, rendered from data the pipeline already holds.

The reasoning step used to ask a model to write all six dimensions in prose,
and the failures were all in what it synthesized (attributing pantry items to
a recipe that doesn't contain them, false "the only recipe that..."
comparisons, wrong numbers), never in what it quoted. So the four factual
dimensions (ingredient match, freshness, nutrition, context) are composed
here, deterministically, from the candidate's match data, the pantry's
expiry data, the nutrition figures and the stated constraints. Variety and
taste are judgments, but everything the user sees under them (what was
eaten recently, what preference scores exist) is rendered here too; the
model's weighing of them reaches the user only as a verified priority in
the summary sentence.

Every function returns {"applies": bool, "reasoning": str, "source": ...},
the shape the frontend already renders, plus the additive "source" key.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from mealsight.config.settings import settings
from mealsight.matching.avoid import ingredient_hits
from mealsight.matching.cuisine import cuisines_match, lookup_cuisine_score, region_of
from mealsight.matching.diet import (
    INGREDIENT_ENFORCED,
    TAG_BACKED,
    UNENFORCED,
    ingredient_violations,
)
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.protein import (
    is_general_protein_request,
    names_include_protein,
    protein_members,
)
from mealsight.recipe_engine.scaling import scaled_cook_time
from mealsight.utils.plurals import count_noun

SOURCE_DATA = "data"


def describe_expiry(days_remaining: Any) -> str | None:
    """Stored days_remaining is negative once an item is past its estimated
    shelf life (pantry.expiring sorts those first on purpose). Printed raw
    as "-49 day(s) left" a model reads the 49 and drops the sign."""
    if not isinstance(days_remaining, int | float):
        return None
    days = int(days_remaining)
    if days < 0:
        return f"expired {count_noun(abs(days), 'day')} ago"
    if days == 0:
        return "expires today"
    return f"expires in {count_noun(days, 'day')}"


def item_names(items: Any, key: str = "name") -> list[str]:
    names: list[str] = []
    for item in items or []:
        name = item.get(key) if isinstance(item, dict) else str(item)
        if isinstance(name, str) and name not in names:
            names.append(name)
    return names


def names_with_importance(items: Any) -> list[str]:
    parts: list[str] = []
    for item in items or []:
        if isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str):
                text = f"{name} ({item['importance']})" if item.get("importance") else name
                if text not in parts:
                    parts.append(text)
        else:
            parts.append(str(item))
    return parts


def _expiry_label(use: dict[str, Any]) -> str:
    expiry = describe_expiry(use.get("days_remaining"))
    return f"{use['name']} ({expiry})" if expiry else str(use["name"])


def expiring_used_by(recipe: dict[str, Any], expiring_by_name: dict[str, Any]) -> list[str]:
    """The expiring items the recipe uses that EARNED freshness credit, each with its expiry in words.

    Read from the recipe's own `expiring_uses`, the list match_rank scored the bonus from
    (pantry/freshness.py), so a recipe is never described as using up expiring food without having been
    credited for it, and an item that has already expired (no credit) is not listed here. Only a recipe
    that carries no such list (one that did not pass through match_rank) falls back to comparing names."""
    if "expiring_uses" in recipe:
        return [_expiry_label(u) for u in recipe["expiring_uses"] if u.get("urgency", 0) > 0]
    used: list[str] = []
    for name in item_names(recipe.get("matched_items")):
        if name.lower() in expiring_by_name:
            expiry = describe_expiry(expiring_by_name[name.lower()])
            used.append(f"{name} ({expiry})" if expiry else name)
    return used


def expired_used_by(recipe: dict[str, Any]) -> list[str]:
    """Items the recipe uses that are past their shelf life but not yet waste. They earn no freshness
    credit, and the cook is told to check them."""
    return [
        _expiry_label(u)
        for u in recipe.get("expiring_uses") or []
        if u.get("urgency", 0) <= 0 and (u.get("days_remaining") or 0) < 0
    ]


def cook_time_fact(
    cook_time: Any,
    max_cook_time: int | None,
    usual: int | None = None,
    *,
    as_written: Any = None,
    relaxed_to: int | None = None,
) -> str:
    """The time, and only the claims about it the data supports.

    cook_time is the figure for the portion being made. When it differs from as_written it is the scaling
    heuristic's estimate (recipe_engine.scaling), not a measured time, and is said to be one. The search
    filters on the time AS WRITTEN, so that is the figure a limit claim is made on. A limit the search had to
    raise (relaxed_to) is reported as relaxed, never as held. usual is a saved preference, passed only when
    the user really saved one: a factory default is not described as theirs."""
    if not isinstance(cook_time, int | float):
        return "Cook time is not recorded for this recipe."
    written = as_written if isinstance(as_written, int | float) else cook_time
    estimated = written != cook_time
    head = (
        f"Takes about {cook_time} min for your portion (an estimate; {written} min as written)"
        if estimated
        else f"Takes {cook_time} min"
    )
    if not max_cook_time:
        if usual:
            if written <= usual:
                return f"{head}, within your saved preference of about {usual} minutes."
            return (
                f"{head}, longer than your saved preference of about {usual} minutes "
                "(a preference, not a limit)."
            )
        return f"{head}."
    if relaxed_to is not None and written > max_cook_time:
        return (
            f"{head}. Your {max_cook_time}-minute limit could not be met: nothing fit, so the search raised "
            f"it to {relaxed_to} minutes. This recipe is not a {max_cook_time}-minute meal."
        )
    if written <= max_cook_time:
        return f"{head}, and {written} min as written is within your {max_cook_time}-minute limit."
    over = int(written) - max_cook_time
    return (
        f"{head}, which EXCEEDS your {max_cook_time}-minute limit by {over} min "
        "(the search had to relax the limit to find anything)."
    )


def _cookable_verdict(recipe: dict[str, Any], substitutes: list[str], partials: list[str]) -> str:
    """What "cookable" actually means for this recipe, not the bare claim: the plain sentence only when
    nothing that matters is missing and nothing is stood in for."""
    if not recipe.get("can_cook"):
        return "cannot be cooked as-is"
    gaps = [
        i
        for i in recipe.get("missing_items") or []
        if isinstance(i, dict) and str(i.get("importance") or "").lower() != "optional"
    ]
    if gaps:
        names = ", ".join(str(i.get("name")) for i in gaps)
        noun = "item" if len(gaps) == 1 else "items"
        tail = " and relies on the substitutions above" if substitutes or partials else ""
        return (
            f"counts as cookable, but only apart from {len(gaps)} important {noun} "
            f"you do not have ({names}){tail}"
        )
    if substitutes or partials:
        return "can be cooked with the substitutions above"
    return "can be cooked with what you have"


def ingredient_match_dimension(
    recipe: dict[str, Any], waste_by_name: dict[str, Any] | None = None
) -> dict[str, Any]:
    have = item_names(recipe.get("matched_items"))
    substitutes = [
        f"{i.get('original')} (you have {i.get('substitute')} instead)"
        for i in recipe.get("substitutable_items") or []
        if isinstance(i, dict)
    ]
    partials = [
        f"{i.get('name')} (you only have {i.get('pantry_match')})"
        for i in recipe.get("partial_matches") or []
        if isinstance(i, dict)
    ]
    missing = names_with_importance(recipe.get("missing_items"))
    total = len(have) + len(substitutes) + len(partials) + len(missing)

    sentences = [f"You have {len(have)} of this recipe's {total} ingredients: {', '.join(have) or 'none'}."]
    if substitutes:
        sentences.append(f"Covered by a substitute: {', '.join(substitutes)}.")
    if partials:
        sentences.append(f"Only a less specific form on hand: {', '.join(partials)}.")
    sentences.append(f"Missing: {', '.join(missing)}." if missing else "Nothing is missing.")
    # Missing only because the pantry's copy is long past its shelf life.
    discarded = [
        f"{name} ({describe_expiry(days)})"
        for name in item_names(recipe.get("missing_items"))
        for key, days in (waste_by_name or {}).items()
        if normalize_ingredient(name) == normalize_ingredient(key)
    ]
    if discarded:
        sentences.append(
            f"Not counted as on hand: your pantry lists {', '.join(discarded)}, too far past its "
            "shelf life to use."
        )
    critical = (
        item_names(recipe.get("critical_missing"), key="name") if recipe.get("critical_missing") else []
    )
    if critical:
        sentences.append(f"Critical missing: {', '.join(critical)}.")
    score = recipe.get("match_score")
    sentences.append(
        f"Ingredient match score {score}; it {_cookable_verdict(recipe, substitutes, partials)}."
    )
    return {"applies": True, "reasoning": " ".join(sentences), "source": SOURCE_DATA}


def freshness_dimension(
    recipe: dict[str, Any], expiring_by_name: dict[str, Any], waste_by_name: dict[str, Any]
) -> dict[str, Any]:
    """Three honest states, which must never be run together:

    - the recipe uses expiring items (applies: a real, positive reason);
    - items ARE close to expiring and the recipe uses none of them (applies: a real tradeoff, and the
      cook is told what is expiring);
    - nothing is close to expiring (does not apply: freshness had nothing to weigh, which is a good
      situation and not a skipped step)."""
    used = expiring_used_by(recipe, expiring_by_name)
    sentences: list[str] = []
    applies = True
    if used:
        sentences.append(
            f"Uses {count_noun(len(used), 'pantry item')} at or near the end of their shelf life: "
            f"{', '.join(used)}."
        )
    elif expiring_by_name:
        soonest_first = sorted(
            expiring_by_name.items(), key=lambda pair: pair[1] if isinstance(pair[1], int | float) else 0
        )
        listed = [
            f"{name} ({expiry})" if (expiry := describe_expiry(days)) else name
            for name, days in soonest_first
        ]
        verdict = "does not use it" if len(listed) == 1 else "uses none of them"
        sentences.append(
            f"Tradeoff: close to expiring in your pantry: {', '.join(listed)}. This recipe {verdict}."
        )
    else:
        applies = False
        sentences.append(
            "Nothing in your pantry is close to expiring, so freshness did not influence this choice."
        )
    # An item past its shelf life earns no credit, however recently: say so, and say to check it first.
    expired = expired_used_by(recipe)
    if expired:
        sentences.append(
            f"Check before cooking: this recipe uses {', '.join(expired)}, past its estimated shelf "
            "life, which earns no freshness credit."
        )
    # An item far past its shelf life is waste, not a freshness win, but if
    # the recipe depends on one the cook must be told to check it first.
    stale = [
        f"{name} ({describe_expiry(waste_by_name[name.lower()])})"
        for name in item_names(recipe.get("matched_items"))
        if name.lower() in waste_by_name
    ]
    if stale:
        sentences.append(
            f"Check before cooking: your pantry lists {', '.join(stale)}, well past their estimated "
            "shelf life; discard anything that has spoiled."
        )
    return {
        "applies": applies or bool(stale) or bool(expired),
        "reasoning": " ".join(sentences),
        "source": SOURCE_DATA,
    }


def is_lower_bound(nutrition: dict[str, Any]) -> bool:
    """A figure computed from only some of the ingredients is a floor, not an estimate. Older results carry
    no flag, so fall back to the coverage they do carry."""
    flag = nutrition.get("lower_bound")
    if isinstance(flag, bool):
        return flag
    pct = nutrition.get("coverage_pct")
    return isinstance(pct, int | float) and pct < 100.0


def nutrition_dimension(recipe: dict[str, Any]) -> dict[str, Any]:
    nutrition = recipe.get("nutrition_info")
    if not isinstance(nutrition, dict):
        return {
            "applies": False,
            "reasoning": "No nutrition figures were calculated for this recipe, so nutrition could not "
            "influence the choice.",
            "source": SOURCE_DATA,
        }
    if nutrition.get("withheld"):
        return {
            "applies": False,
            "reasoning": f"No nutrition figures are given for this recipe. {nutrition.get('coverage_note')}",
            "source": SOURCE_DATA,
        }
    fields = [
        ("calories", "kcal", "kcal"),
        ("protein_g", "protein", "g"),
        ("carbs_g", "carbs", "g"),
        ("fat_g", "fat", "g"),
        ("fiber_g", "fiber", "g"),
        ("sodium_mg", "sodium", "mg"),
    ]
    floor = is_lower_bound(nutrition)
    lead = "at least " if floor else ""
    parts = []
    for key, label, unit in fields:
        if key in nutrition:
            parts.append(
                f"{lead}{nutrition[key]} kcal"
                if label == "kcal"
                else f"{lead}{nutrition[key]} {unit} {label}"
            )
    servings = nutrition.get("servings")
    basis = f"Per serving (recipe sized for {count_noun(servings, 'serving')})" if servings else "Per serving"
    sentences = [f"{basis}: {', '.join(parts)}."]
    coverage = nutrition.get("coverage_note") or nutrition.get("coverage_pct")
    if coverage:
        sentences.append(str(coverage))
    tags = nutrition.get("tags")
    if tags:
        sentences.append(f"Tagged: {', '.join(str(t).replace('_', ' ') for t in tags)}.")
    return {"applies": True, "reasoning": " ".join(sentences), "source": SOURCE_DATA}


def _recipe_ingredient_names(recipe: dict[str, Any]) -> list[str]:
    names = item_names(recipe.get("matched_items")) + item_names(recipe.get("missing_items"))
    names += item_names(recipe.get("partial_matches")) + item_names(
        recipe.get("substitutable_items"), key="original"
    )
    return names


def context_dimension(
    recipe: dict[str, Any],
    unified: Any,
    context_signals: dict[str, Any],
    candidates: list[dict[str, Any]] | None = None,
    pantry_names: list[str] | None = None,
    cook_time_relaxed_to: int | None = None,
) -> dict[str, Any]:
    servings = getattr(unified, "servings", None)
    # The time shown for a recipe is the time for the portion the user gets: the same scaled figure the
    # response header prints (recipe_engine.scaling.scaled_cook_time is the one place it is decided).
    as_written = recipe.get("cook_time_minutes")
    cook_time, scale_note = (
        scaled_cook_time(as_written, recipe.get("servings_base"), servings)
        if isinstance(as_written, int)
        else (as_written, None)
    )
    saved_time = (
        getattr(unified, "max_cook_time_minutes", None)
        if getattr(unified, "max_cook_time_is_default", False)
        and not getattr(unified, "max_cook_time_is_factory_default", False)
        else None
    )
    sentences = [
        cook_time_fact(
            cook_time,
            getattr(unified, "stated_max_cook_time_minutes", None),
            saved_time,
            as_written=as_written,
            relaxed_to=cook_time_relaxed_to,
        )
    ]
    if scale_note:
        sentences.append(
            f"That is scaled from {as_written} min as written for {recipe.get('servings_base')}."
        )
    if servings:
        if getattr(unified, "servings_is_default", False):
            sentences.append(
                f"Sized for {count_noun(servings, 'serving')}: no household size is saved and none was "
                "stated, so that was assumed."
            )
        elif getattr(unified, "servings_from_profile", False):
            sentences.append(f"Sized for {count_noun(servings, 'serving')}, your saved household size.")
        else:
            sentences.append(f"Sized for {count_noun(servings, 'serving')}.")
    meal_type = context_signals.get("meal_type")
    if meal_type:
        sentences.append(f"Meal type right now: {meal_type}.")
    complexity = context_signals.get("complexity_suggestion")
    if complexity:
        sentences.append(str(complexity))

    cuisine_asked = getattr(unified, "cuisine_preference", None)
    cuisine = recipe.get("cuisine")
    if cuisine_asked:
        if isinstance(cuisine, str) and cuisines_match(str(cuisine_asked), cuisine):
            region = region_of(str(cuisine_asked))
            sentences.append(
                f"Cuisine: {cuisine}, within the {region} region you asked for."
                if region
                else f"Cuisine: {cuisine}, as you asked."
            )
        else:
            sentences.append(
                f"You asked for {cuisine_asked} cuisine; this recipe is {cuisine}, "
                "so that request is not met."
            )

    protein = getattr(unified, "protein_preference", None)
    if protein:
        fact = _protein_fact(str(protein), recipe)
        if getattr(unified, "protein_preference_is_default", False):
            fact = fact.replace("Protein preference (", "Protein preference from your saved profile (", 1)
        sentences.append(fact)
        if protein_met(str(protein), recipe) is False and not is_general_protein_request(str(protein)):
            sentences.append(
                protein_shortfall_note(
                    str(protein),
                    candidates or [],
                    pantry_names or [],
                    list(getattr(unified, "dietary_restrictions", None) or []),
                    list(getattr(unified, "avoid_ingredients", None) or []),
                )
            )

    sentences.extend(dietary_facts(recipe, list(getattr(unified, "dietary_restrictions", None) or [])))

    avoid = [a for a in (getattr(unified, "avoid_ingredients", None) or []) if a]
    if avoid:
        present = {normalize_ingredient(n) for n in _recipe_ingredient_names(recipe)}
        hits = [a for a in avoid if normalize_ingredient(a) in present]
        if hits:
            sentences.append(f"WARNING: contains an ingredient you asked to avoid: {', '.join(hits)}.")
        else:
            sentences.append(f"None of this recipe's ingredients is on your avoid list ({', '.join(avoid)}).")
    return {"applies": True, "reasoning": " ".join(sentences), "source": SOURCE_DATA}


def dietary_facts(recipe: dict[str, Any], restrictions: list[str]) -> list[str]:
    """One sentence per restriction, stating how it was actually checked
    (mealsight.matching.diet). A restriction with no corpus tag is never
    reported as "not tagged": that would be true of every recipe and say
    nothing. And a restriction the system cannot check is said to be
    unenforced, not implied to be met."""
    tags = {str(t) for t in recipe.get("dietary_tags") or []}
    names = _recipe_ingredient_names(recipe)
    sentences: list[str] = []
    for restriction in restrictions:
        if restriction in TAG_BACKED:
            has = restriction.replace("-", "_") in tags
            sentences.append(
                f"Dietary restriction {restriction}: this recipe "
                f"{'carries' if has else 'does NOT carry'} the {restriction} tag."
            )
        elif restriction in INGREDIENT_ENFORCED:
            problems = ingredient_violations(restriction, names)
            if problems:
                sentences.append(f"WARNING: breaks your {restriction} restriction: {', '.join(problems)}.")
            else:
                limit = INGREDIENT_ENFORCED[restriction].limitation
                sentences.append(
                    f"Dietary restriction {restriction}: none of this recipe's {len(names)} ingredients "
                    f"matched what {restriction} excludes. {limit}".strip()
                )
        else:
            reason = UNENFORCED.get(restriction, "The system cannot verify it.")
            sentences.append(f"NOT ENFORCED: {restriction}. {reason} This recipe may not meet it.")
    return sentences


def protein_met(protein: str, recipe: dict[str, Any]) -> bool | None:
    """Whether the recipe satisfies the protein request, or None when there
    is not enough data to say (a general "high-protein" ask with no
    nutrition figures)."""
    lowered = protein.lower()
    if "protein" in lowered:  # a general preference such as "high-protein"
        nutrition = recipe.get("nutrition_info")
        if isinstance(nutrition, dict) and nutrition.get("withheld"):
            return None  # no figures were given, so "not high protein" would be a claim nobody measured
        tags = nutrition.get("tags") if isinstance(nutrition, dict) else None
        return ("high_protein" in tags) if isinstance(tags, list) else None
    return names_include_protein(_recipe_ingredient_names(recipe), protein)


def protein_shortfall_note(
    protein: str,
    candidates: list[dict[str, Any]],
    pantry_names: list[str],
    restrictions: list[str] | None = None,
    avoided: list[str] | None = None,
) -> str:
    """Said when the chosen recipe does not meet a specific protein
    preference: whether that is because nothing cookable does, and whether
    the pantry has any of it at all. Never lets a substitute pass as the
    thing asked for."""
    considered = len(candidates)
    # The cause first: a protein the user's own restrictions or avoid list rule out is not missing from the
    # pantry, it is excluded, and the pantry has nothing to do with it.
    for restriction in restrictions or []:
        if ingredient_violations(restriction, [protein]):
            return (
                f"Your {restriction} restriction rules out {protein}, so no recipe built around it was "
                f"considered. This recipe does not meet that preference; it is the best cookable option "
                f"among the {considered} considered."
            )
    if ingredient_hits([a for a in avoided or [] if a], [protein]):
        return (
            f"You asked to avoid {protein}, so no recipe built around it was considered. This recipe does "
            f"not meet that preference; it is the best cookable option among the {considered} considered."
        )
    cookable_with = [c for c in candidates if c.get("can_cook") and protein_met(protein, c)]
    if cookable_with:
        names = ", ".join(str(c.get("name")) for c in cookable_with[:2])
        return f"A cookable recipe with {protein} was available ({names}); it did not win overall."
    members = protein_members(protein)
    from mealsight.matching.protein import ingredient_is_protein

    has_any = any(ingredient_is_protein(n, members) for n in pantry_names)
    if has_any:
        return (
            f"None of the {considered} recipes considered that include {protein} can be cooked with what "
            "you have, so this recipe does not meet that preference; it is the best cookable option."
        )
    return (
        f"Your pantry has no {protein}, so no recipe built around it is cookable right now. This recipe "
        f"does not meet that preference; it is the best cookable option among the {considered} considered."
    )


def _protein_fact(protein: str, recipe: dict[str, Any]) -> str:
    met = protein_met(protein, recipe)
    if "protein" in protein.lower():
        if met is None:
            return f"Protein preference ({protein}): no nutrition figures were calculated to check it."
        negation = "" if met else "not "
        return f"Protein preference ({protein}): this recipe is {negation}tagged high protein."
    if met:
        return f"Protein preference ({protein}): the recipe includes {protein}."
    return f"Protein preference ({protein}): none of this recipe's ingredients is {protein}."


_REPETITION_WORDS = {
    "acceptable": "no repetition concern",
    "suggest_alternative": "a different recipe would add more variety",
    "too_repetitive": "this would be a repeat",
}


def _repetition_sentence(recipe: dict[str, Any], recommendation: str, window: int) -> str:
    """The repetition verdict in words, with the reason the rule gave and the window it looked at."""
    verdict = _REPETITION_WORDS.get(recommendation, recommendation.replace("_", " "))
    reason = recipe.get("repetition_reason")
    if recommendation == "acceptable" or not reason:
        return f"Repetition check over the last {window} days: {verdict}."
    return f"Repetition check over the last {window} days: {verdict}. {reason}"


def variety_dimension(recipe: dict[str, Any], meal_history: list[dict[str, Any]]) -> dict[str, Any]:
    recent = [
        str(m.get("recipe_name") or m.get("name"))
        for m in meal_history
        if m.get("recipe_name") or m.get("name")
    ]
    repetition = recipe.get("repetition_recommendation")
    if not recent and not repetition:
        return {
            "applies": False,
            "reasoning": "No recent meals are on record, so nothing counted against this recipe "
            "for repetition.",
            "source": SOURCE_DATA,
        }
    window = settings.repetition_window_days
    cutoff = date.today() - timedelta(days=window)
    inside: list[str] = []
    earlier: list[str] = []
    for meal in meal_history:
        label = str(meal.get("recipe_name") or meal.get("name") or "")
        if not label:
            continue
        try:
            when = date.fromisoformat(str(meal.get("date"))[:10])
        except ValueError:
            when = None
        (earlier if when is not None and when < cutoff else inside).append(label)
    sentences = []
    if inside:
        sentences.append(
            f"Meals in the last {window} days, the window the repetition check uses: {', '.join(inside)}."
        )
    else:
        sentences.append(f"No meals in the last {window} days, the window the repetition check uses.")
    if earlier:
        sentences.append(f"Earlier on record, not counted by that check: {', '.join(earlier)}.")
    if repetition:
        sentences.append(_repetition_sentence(recipe, str(repetition), window))
    return {"applies": True, "reasoning": " ".join(sentences), "source": SOURCE_DATA}


def rating_stars(info: dict[str, Any] | None) -> str | None:
    """The user's own average star rating of a recipe, recovered from its shrunk score and rating count
    (the exact inverse of the shrinkage in user_intelligence.scoring): 1 rating of 1 star is "1", two ratings
    of 5 and 4 are "4.5"."""
    if not info or not info.get("data_points"):
        return None
    count = int(info["data_points"])
    raw_mean = (float(info["score"]) * (count + 3.0) - 1.5) / count
    stars = round(1 + 4 * raw_mean, 1)
    return f"{stars:g}"


def rating_sentence(recipe: dict[str, Any], candidates: list[dict[str, Any]] | None) -> str | None:
    """What the user's past rating of THIS recipe did to its ranking, said plainly, including when a recipe
    they rated badly is recommended anyway."""
    info = recipe.get("recipe_rating")
    stars = rating_stars(info if isinstance(info, dict) else None)
    adjustment = float(recipe.get("rating_adjustment") or 0.0)
    if stars is None or adjustment == 0.0:
        return None
    count = int(info["data_points"]) if isinstance(info, dict) else 0
    basis = f"You rated this recipe {stars}/5" + (f" on average over {count} ratings." if count > 1 else ".")
    if adjustment > 0:
        return f"{basis} That raised its ranking."
    others = [
        c for c in candidates or [] if c.get("can_cook") and c.get("recipe_id") != recipe.get("recipe_id")
    ]
    if not others:
        return (
            f"{basis} That lowered its ranking, but no other recipe among the {len(candidates or [])} "
            "considered can be cooked right now, so it is still recommended."
        )
    own = float(recipe.get("composite_score") or 0.0)
    higher = [c for c in others if float(c.get("composite_score") or 0.0) > own]
    if higher:
        return f"{basis} That lowered its ranking; {higher[0].get('name')} ranked higher."
    return (
        f"{basis} That lowered its ranking, but nothing else that can be cooked ranked higher even so, "
        "so it is still recommended."
    )


def taste_dimension(
    recipe: dict[str, Any], user_profile: dict[str, Any], candidates: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    scores = user_profile.get("cuisine_preferences") or {}
    disliked = [str(d) for d in (user_profile.get("disliked_ingredients") or [])]
    rating = rating_sentence(recipe, candidates)
    if not scores and not disliked and not rating:
        return {
            "applies": False,
            "reasoning": "No taste or cuisine preferences are on file yet, so this choice was not "
            "personalised by taste; ratings and cooked meals build them.",
            "source": SOURCE_DATA,
        }
    sentences: list[str] = [rating] if rating else []
    if scores:
        listed = ", ".join(f"{k} {v}" for k, v in scores.items())
        cuisine = recipe.get("cuisine")
        raw_score = lookup_cuisine_score(scores, cuisine if isinstance(cuisine, str) else None, -1.0)
        score: float | None = None if raw_score < 0 else raw_score
        sentences.append(f"Cuisine preference scores on file: {listed}.")
        sentences.append(
            f"This recipe is {cuisine}, scored {score}."
            if score is not None
            else f"This recipe is {cuisine}, which has no score on file."
        )
    if disliked:
        hits = ingredient_hits(disliked, _recipe_ingredient_names(recipe))
        sentences.append(
            f"WARNING: contains an ingredient you dislike ({', '.join(hits)}); "
            "no cookable alternative was found."
            if hits
            else f"Contains none of your disliked ingredients ({', '.join(disliked)})."
        )
    return {"applies": True, "reasoning": " ".join(sentences), "source": SOURCE_DATA}


def use_up_status(recipe: dict[str, Any], name: str) -> bool:
    """Whether the recipe uses an ingredient the user asked to use up (the same ingredient-word match the
    avoid list uses, so "milk" is found in "whole milk" and not in "coconut milk" lookalikes by accident)."""
    return bool(ingredient_hits([name], _recipe_ingredient_names(recipe)))


def _with_use_up(
    freshness: dict[str, Any], recipe: dict[str, Any], unified: Any, pantry_names: list[str] | None
) -> dict[str, Any]:
    """The user's own "use up the milk" is a freshness request: say whether this recipe honours it."""
    asked = list(getattr(unified, "use_up", None) or [])
    if not asked:
        return freshness
    sentences = [freshness["reasoning"]]
    have = {normalize_ingredient(n) for n in (pantry_names or [])}
    for name in asked:
        if pantry_names is not None and normalize_ingredient(name) not in have:
            sentences.append(f"You asked to use up the {name}, but it is not in your pantry.")
        elif use_up_status(recipe, name):
            sentences.append(f"You asked to use up the {name}: this recipe uses it.")
        else:
            sentences.append(f"You asked to use up the {name}: this recipe does not use it.")
    return {**freshness, "applies": True, "reasoning": " ".join(sentences)}


def compose_reasoning(
    recipe: dict[str, Any],
    *,
    unified: Any,
    expiring_items: list[dict[str, Any]],
    waste_candidates: list[dict[str, Any]],
    user_profile: dict[str, Any],
    meal_history: list[dict[str, Any]],
    context_signals: dict[str, Any],
    candidates: list[dict[str, Any]] | None = None,
    pantry_names: list[str] | None = None,
    cook_time_relaxed_to: int | None = None,
) -> dict[str, Any]:
    expiring_by_name = {
        str(i["name"]).lower(): i.get("days_remaining") for i in expiring_items if i.get("name")
    }
    waste_by_name = {
        str(i["name"]).lower(): -abs(int(i.get("days_overdue", 0))) for i in waste_candidates if i.get("name")
    }
    return {
        "ingredient_match_reasoning": ingredient_match_dimension(recipe, waste_by_name),
        "freshness_reasoning": _with_use_up(
            freshness_dimension(recipe, expiring_by_name, waste_by_name), recipe, unified, pantry_names
        ),
        "nutrition_reasoning": nutrition_dimension(recipe),
        "variety_reasoning": variety_dimension(recipe, meal_history),
        "context_reasoning": context_dimension(
            recipe, unified, context_signals, candidates, pantry_names, cook_time_relaxed_to
        ),
        "taste_reasoning": taste_dimension(recipe, user_profile, candidates),
    }
