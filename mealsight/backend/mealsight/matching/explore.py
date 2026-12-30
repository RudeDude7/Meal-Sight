"""The "what if I had these" explorer: re-matching a shortlist against a hypothetical pantry.

When nothing is cookable, the user can tick ingredients they could buy or borrow and see what would
open up. This is the same deterministic matcher the recommendation used (match_recipe), run again over
the same shortlist with the ticked names added to the pantry. No model is called and nothing is written
anywhere: it takes an ExploreContext (the shortlist and the constraints in force, carried in the
recommendation result) and returns an answer.

What "unlocks" means, and does not mean: the shortlist is the search's candidate pool (up to 20
recipes, chosen for the meal type, cuisine, time and dietary constraints the user asked for), not the
whole recipe corpus. An ingredient that unlocks nothing here may unlock something outside the shortlist.

Constraints are enforced HERE, not assumed from how the shortlist was built:
- A shortlisted recipe that breaks a dietary restriction (its corpus tag is missing, or its ingredient
  list breaks an ingredient-enforced one), contains an avoided or disliked ingredient, or is an avoided
  dish is excluded, and the exclusion is reported. Its missing ingredients are never offered.
- A ticked ingredient that would break a restriction is dropped with a reason, not ignored. For
  restrictions backed by a corpus tag the check is the corpus's own definition
  (mealsight.matching.diet.derive_dietary_tags): an ingredient is dropped exactly when a recipe containing
  it would not have been tagged vegetarian. The reason says which: "it is not vegetarian" when it breaks the
  restriction, "it cannot be confirmed vegetarian" when it is a known-ambiguous one (bread, stock cubes,
  wine).
- Restrictions the system cannot check (see mealsight.matching.diet.UNENFORCED) are returned so the
  caller can say so.
"""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from mealsight.db.connection import Database
from mealsight.matching.avoid import dish_hits as avoid_dish_hits
from mealsight.matching.avoid import ingredient_hits as avoid_ingredient_hits
from mealsight.matching.diet import (
    INGREDIENT_ENFORCED,
    TAG_BACKED,
    derive_dietary_tags,
    ingredient_violations,
    split_restrictions,
    violated_ingredient_restrictions,
)
from mealsight.matching.matcher import (
    MatchContext,
    RecipeIngredientInput,
    build_match_context,
    match_recipe,
    parse_recipe_ingredients,
)
from mealsight.matching.models import MatchResult
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.pantry.sufficiency import Sufficiency, check_sufficiency
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.matching.explore")

MAX_POOL = 30
MAX_PANTRY_NAMES = 500
MAX_TICKED = 200
MAX_TERMS = 100  # avoid / dislike terms the explorer holds
MAX_NAME_LENGTH = 80
CLOSEST_SHOWN = 3
UNLOCKING_RECIPES_SHOWN = 4

_IMPORTANCE_RANK = {"critical": 0, "important": 1, "optional": 2}


def fit_terms(terms: Sequence[str], label: str) -> list[str]:
    """The terms an ExploreContext can hold. The explorer only re-checks what a ticked ingredient would
    change; the recommendation and the plan have already been matched against EVERY term, so a list longer
    than the context holds is cut here (and logged) instead of failing the whole result."""
    kept = list(terms)
    if len(kept) > MAX_TERMS:
        logger.warning("explore_terms_cut", label=label, had=len(kept), kept=MAX_TERMS)
        kept = kept[:MAX_TERMS]
    return kept


class ExploreStock(BaseModel):
    """One pantry row as the explorer sees it: enough to say whether there is enough of it, nothing more."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None = None
    unit: str | None = None
    package_amount: float | None = None
    package_unit: str | None = None
    remaining_amount: float | None = None


class ExploreContext(BaseModel):
    """Everything the explorer needs, carried in the recommendation result so the endpoint keeps no state."""

    model_config = ConfigDict(frozen=True)

    recipe_ids: list[str] = Field(max_length=MAX_POOL)
    pantry_names: list[str] = Field(max_length=MAX_PANTRY_NAMES)
    dietary_restrictions: list[str] = Field(default_factory=list, max_length=30)
    avoid_terms: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    avoid_dishes: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    disliked_terms: list[str] = Field(default_factory=list, max_length=MAX_TERMS)
    # The pantry's rows (with amounts) and the servings being cooked, so a card can say "have 1 of
    # 3": a display signal only, never part of whether a recipe can be cooked. Absent, no
    # sufficiency is shown.
    pantry_rows: list[ExploreStock] = Field(default_factory=list, max_length=MAX_PANTRY_NAMES)
    servings: int | None = Field(default=None, ge=1, le=100)


class ExploreIngredient(BaseModel):
    """One missing ingredient, ranked by what adding it (on top of what is ticked) would open up."""

    model_config = ConfigDict(frozen=True)

    name: str
    importance: Literal["critical", "important", "optional"]
    needed_by: int
    unlocks_alone: int
    unlocks: list[str]


class ExploreRecipe(BaseModel):
    model_config = ConfigDict(frozen=True)

    recipe_id: str
    name: str
    cuisine: str | None
    cook_time_minutes: int | None
    match_score: float
    can_cook: bool
    still_missing: list[str]
    newly_cookable: bool
    # Is there enough of what you already have? Only for lines the real pantry matched (ticks are
    # hypothetical).
    sufficiency: Sufficiency | None = None


class ExcludedRecipe(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    reason: str


class DroppedTick(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    reason: str


class ExploreResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    pool_size: int
    considered: int
    excluded: list[ExcludedRecipe]
    # Shortlisted recipes that contain something disliked but were KEPT, because every recipe left on the
    # shortlist does (a dislike is weaker than an avoid-list entry).
    kept_despite_dislike: list[ExcludedRecipe] = []
    ticked: list[str]
    dropped_ticks: list[DroppedTick]
    unenforced_restrictions: list[str]
    ingredients: list[ExploreIngredient]
    cookable: list[ExploreRecipe]
    cookable_before: int
    closest: list[ExploreRecipe]
    elapsed_ms: float


@dataclass(frozen=True)
class _Prepared:
    recipe_id: str
    name: str
    cuisine: str | None
    cook_time_minutes: int | None
    ingredients: list[RecipeIngredientInput]
    ingredients_json: str = "[]"
    servings_base: int | None = None


def _restriction_key(restriction: str) -> str:
    return restriction.strip().lower().replace("_", "-")


def tick_violation(name: str, restrictions: Sequence[str], avoid_terms: Sequence[str]) -> str | None:
    """Why adding this ingredient would break a constraint, or None when it is fine."""
    for restriction in restrictions:
        if restriction in TAG_BACKED:
            tag = restriction.replace("-", "_")
            if tag not in derive_dietary_tags([name]):
                if ingredient_violations(restriction, [name]):
                    return f"it is not {restriction}"
                # Not known to break it, but it cannot be verified either (diet.SUPPRESSORS), and a
                # restriction is a hard filter: left out, with the honest reason.
                # The lexicon's reason is for the people who maintain it ("naan (naan): not verifiable; ..."):
                # the user is told only what it means for them.
                return f"it is often made with something that is not {restriction}"
        elif restriction in INGREDIENT_ENFORCED:
            hits = violated_ingredient_restrictions([restriction], [name])
            if hits:
                return f"it breaks {restriction} ({hits[0].split(': ', 1)[-1]})"
    hit = avoid_ingredient_hits(list(avoid_terms), [name])
    if hit:
        return f"you asked to avoid {hit[0]}"
    return None


def _exclusion_reason(
    context: ExploreContext, split_tags: set[str], ingredient_rules: list[str], row: dict[str, object]
) -> str | None:
    names = [str(item["name"]) for item in json.loads(str(row["ingredients"]))]
    tags = set(json.loads(str(row["dietary_tags"])) if row["dietary_tags"] else [])
    missing_tags = sorted(split_tags - tags)
    if missing_tags:
        return f"not {', '.join(t.replace('_', '-') for t in missing_tags)}"
    broken = violated_ingredient_restrictions(ingredient_rules, names)
    if broken:
        return broken[0]
    avoided = avoid_ingredient_hits(context.avoid_terms, names)
    if avoided:
        return f"contains {', '.join(avoided)}, which you asked to avoid"
    dish = avoid_dish_hits(context.avoid_dishes, str(row["name"]))
    if dish:
        return f"is a dish you asked to avoid ({', '.join(dish)})"
    return None


def _dislike_reason(context: ExploreContext, row: dict[str, object]) -> str | None:
    """A dislike is weaker than an allergy or an avoid-list entry (the recommendation treats it the same way:
    match_rank drops a disliked recipe only while something else you can cook remains), so it is judged
    apart from _exclusion_reason."""
    names = [str(item["name"]) for item in json.loads(str(row["ingredients"]))]
    disliked = avoid_ingredient_hits(context.disliked_terms, names)
    return f"contains {', '.join(disliked)}, which you dislike" if disliked else None


def _result_for(prepared: _Prepared, result: MatchResult, before: dict[str, bool]) -> ExploreRecipe:
    required_first = sorted(result.missing_items, key=lambda m: _IMPORTANCE_RANK[m.importance])
    return ExploreRecipe(
        recipe_id=prepared.recipe_id,
        name=prepared.name,
        cuisine=prepared.cuisine,
        cook_time_minutes=prepared.cook_time_minutes,
        match_score=result.match_score,
        can_cook=result.can_cook,
        still_missing=[m.name for m in required_first],
        newly_cookable=result.can_cook and not before.get(prepared.recipe_id, False),
    )


async def explore(
    db: Database,
    context: ExploreContext,
    ticked: Sequence[str],
    match_context: MatchContext | None = None,
) -> ExploreResult:
    """Re-matches the shortlist against the pantry plus `ticked`. Pure: reads recipes, writes nothing."""
    started = time.perf_counter()
    match_context = match_context or await build_match_context(db)
    synonyms = match_context.synonym_map
    restrictions = [_restriction_key(r) for r in context.dietary_restrictions]
    split = split_restrictions(restrictions)
    split_tags = set(split.tag_filters)
    substitute_avoid = [*context.avoid_terms, *context.disliked_terms]

    # 1. The shortlist, with every constraint enforced here.
    ids = list(dict.fromkeys(context.recipe_ids))
    rows: dict[str, dict[str, object]] = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        fetched = await db.fetch_all(
            "SELECT id, name, cuisine, cook_time_minutes, dietary_tags, ingredients, servings_base "  # noqa: S608
            f"FROM recipes WHERE id IN ({marks})",
            tuple(ids),
        )
        rows = {str(r["id"]): dict(r) for r in fetched}
    prepared: list[_Prepared] = []
    excluded: list[ExcludedRecipe] = []
    survivors: list[tuple[str, dict[str, object]]] = []
    for recipe_id in ids:
        row = rows.get(recipe_id)
        if row is None:
            continue
        reason = _exclusion_reason(context, split_tags, split.ingredient, row)
        if reason is not None:
            excluded.append(ExcludedRecipe(name=str(row["name"]), reason=reason))
            continue
        survivors.append((recipe_id, row))
    # A dislike removes a recipe only while another one on the shortlist is free of it; if every recipe left
    # contains something disliked they all stay, and the result says so.
    disliked_reasons = {rid: _dislike_reason(context, row) for rid, row in survivors}
    some_free_of_dislikes = any(reason is None for reason in disliked_reasons.values())
    kept_despite_dislike: list[ExcludedRecipe] = []
    for recipe_id, row in survivors:
        minutes = row["cook_time_minutes"]
        dislike = disliked_reasons[recipe_id]
        if dislike is not None:
            if some_free_of_dislikes:
                excluded.append(ExcludedRecipe(name=str(row["name"]), reason=dislike))
                continue
            kept_despite_dislike.append(ExcludedRecipe(name=str(row["name"]), reason=dislike))
        prepared.append(
            _Prepared(
                recipe_id=recipe_id,
                name=str(row["name"]),
                cuisine=row["cuisine"] if isinstance(row["cuisine"], str) else None,
                cook_time_minutes=minutes if isinstance(minutes, int) else None,
                ingredients=parse_recipe_ingredients(str(row["ingredients"])),
                ingredients_json=str(row["ingredients"]),
                servings_base=row["servings_base"] if isinstance(row["servings_base"], int) else None,
            )
        )

    # 2. The ticks: a violating one is dropped, with the reason, and never reaches the matcher.
    accepted: list[str] = []
    dropped: list[DroppedTick] = []
    seen: set[str] = set()
    for raw in list(ticked)[:MAX_TICKED]:
        name = " ".join(str(raw).split())[:MAX_NAME_LENGTH]
        canonical = resolve_canonical(normalize_ingredient(name), synonyms)
        if not canonical:
            dropped.append(DroppedTick(name=name or "(blank)", reason="it does not name an ingredient"))
            continue
        if canonical in seen:
            continue
        seen.add(canonical)
        why = tick_violation(canonical, restrictions, context.avoid_terms)
        if why is not None:
            dropped.append(DroppedTick(name=canonical, reason=why))
            continue
        accepted.append(canonical)

    def match(entry: _Prepared, pantry: Sequence[str]) -> MatchResult:
        return match_recipe(
            entry.ingredients,
            pantry,
            match_context.substitution_map,
            synonyms,
            restrictions,
            substitute_avoid,
        )

    # 3. Before (the pantry alone) and now (pantry plus ticks).
    base_pantry = list(context.pantry_names)
    hypothetical = [*base_pantry, *accepted]
    before = {p.recipe_id: match(p, base_pantry).can_cook for p in prepared}
    now: dict[str, MatchResult] = {p.recipe_id: match(p, hypothetical) for p in prepared}

    # 4. Rank what is still missing by what adding it alone would open up.
    needed: dict[str, list[_Prepared]] = {}
    importance: dict[str, str] = {}
    for entry in prepared:
        if now[entry.recipe_id].can_cook:
            continue
        for item in now[entry.recipe_id].missing_items:
            needed.setdefault(item.name, []).append(entry)
            best = importance.get(item.name)
            if best is None or _IMPORTANCE_RANK[item.importance] < _IMPORTANCE_RANK[best]:
                importance[item.name] = item.importance
    ranked: list[ExploreIngredient] = []
    for name, entries in needed.items():
        unlocked = [e.name for e in entries if match(e, [*hypothetical, name]).can_cook]
        ranked.append(
            ExploreIngredient(
                name=name,
                importance=importance[name],  # type: ignore[arg-type]
                needed_by=len(entries),
                unlocks_alone=len(unlocked),
                unlocks=unlocked[:UNLOCKING_RECIPES_SHOWN],
            )
        )
    ranked.sort(key=lambda i: (-i.unlocks_alone, -i.needed_by, _IMPORTANCE_RANK[i.importance], i.name))

    cookable = sorted(
        (_result_for(p, now[p.recipe_id], before) for p in prepared if now[p.recipe_id].can_cook),
        key=lambda r: (-r.match_score, r.name),
    )
    not_yet = [_result_for(p, now[p.recipe_id], before) for p in prepared if not now[p.recipe_id].can_cook]
    not_yet.sort(key=lambda r: (len(r.still_missing), -r.match_score, r.name))

    closest = not_yet[:CLOSEST_SHOWN]
    if context.pantry_rows:
        by_id = {p.recipe_id: p for p in prepared}
        stock = [row.model_dump() for row in context.pantry_rows]

        def with_sufficiency(card: ExploreRecipe) -> ExploreRecipe:
            entry = by_id[card.recipe_id]
            matched = [
                {"name": m.name, "recipe_name": m.recipe_name} for m in now[card.recipe_id].matched_items
            ]
            checked = check_sufficiency(
                json.loads(entry.ingredients_json),
                matched,
                stock,
                servings=context.servings or entry.servings_base or 1,
                servings_base=entry.servings_base,
            )
            return card.model_copy(update={"sufficiency": checked})

        cookable = [with_sufficiency(card) for card in cookable]
        closest = [with_sufficiency(card) for card in closest]

    return ExploreResult(
        pool_size=len(ids),
        considered=len(prepared),
        excluded=excluded,
        kept_despite_dislike=kept_despite_dislike,
        ticked=accepted,
        dropped_ticks=dropped,
        unenforced_restrictions=split.unenforced,
        ingredients=ranked,
        cookable=cookable,
        cookable_before=sum(1 for value in before.values() if value),
        closest=closest,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
    )
