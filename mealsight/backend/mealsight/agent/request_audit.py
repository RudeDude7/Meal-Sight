"""Says, on the result, whether each thing the user asked for was heard and what happened to it.

The cuisine request already had this ("You asked for North African cuisine; this recipe is Tunisian, so that
request is not met", reason.py). It was wired for nothing else, so a dish the collection lacks, a food the
user's own restrictions rule out, a taste that could not be matched or an ingredient to use up ended in
silence: the user got a recipe and no sign that the message was read. Every sentence here is built from the
pipeline's own data (the request as understood, the recipe actually returned, the restrictions in force)
and says only what is true of them.

An item the data cannot settle (a mood the recipe has no field for) is not claimed either way."""

from __future__ import annotations

import json
import re
from typing import Any

from mealsight.agent.reasoning_facts import _recipe_ingredient_names, use_up_status
from mealsight.agent.state import MealSightState
from mealsight.db.connection import get_recipe_db
from mealsight.matching.diet import ingredient_violations
from mealsight.matching.normalize import normalize_ingredient
from mealsight.pantry.expiring import usable_pantry_names
from mealsight.perception.models import stated_anything
from mealsight.recipe_engine.search import search_recipes
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.agent.request_audit")

_FILLER_WORDS = (
    "a an the some any with and or on top of for i me my want wants like would please something anything "
    "have get make need to in it that this dish meal recipe classic traditional homemade simple easy quick "
    "tasty delicious good great nice big favourite favorite dinner lunch breakfast supper tonight food"
)
_FILLER = frozenset(_FILLER_WORDS.split())  # noqa: SIM905 - kept as prose so the list stays readable

# Tastes the recipe data can settle: the ingredient words that make a dish what the word says.
_TASTE_WORDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "sweet": (
        frozenset(
            [
                "sugar",
                "honey",
                "chocolate",
                "syrup",
                "caramel",
                "vanilla",
                "cocoa",
                "jam",
                "condensed",
                "marzipan",
            ]
        ),
        frozenset({"dessert"}),
    ),
    "creamy": (
        frozenset(
            ["cream", "milk", "yogurt", "yoghurt", "cheese", "butter", "mascarpone", "custard", "ricotta"]
        ),
        frozenset(),
    ),
}


# A cuisine pool this small or smaller is called thin on the page.
THIN_POOL = 3


def _tokens(text: str, ignore: frozenset[str] = frozenset()) -> list[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return [
        normalize_ingredient(w) or w for w in words if w not in _FILLER and w not in ignore and len(w) > 2
    ]


def _recipe_text(recipe: dict[str, Any]) -> tuple[str, set[str]]:
    name = str(recipe.get("name") or "")
    words = set(_tokens(name))
    for ingredient in _recipe_ingredient_names(recipe):
        words.update(_tokens(ingredient))
    return name, words


def _chosen_entry(state: MealSightState) -> dict[str, Any] | None:
    top = state.get("top_recommendation") or {}
    recipe_id = (
        top.get("recipe_id") if top.get("available") else (state.get("closest_recipe") or {}).get("recipe_id")
    )
    return next(
        (c for c in state.get("matched_recipes") or [] if recipe_id and c.get("recipe_id") == recipe_id),
        None,
    )


async def _collection_matches(tokens: list[str]) -> list[dict[str, Any]]:
    """Recipes in the collection whose NAME holds every content word of the request: "pierogi" finds
    Pierogi, "new york cheesecake" finds the recipe of that name."""
    if not tokens:
        return []
    clause = " AND ".join("LOWER(name) LIKE ?" for _ in tokens)
    rows = await get_recipe_db().fetch_all(
        f"SELECT id, name, ingredients FROM recipes WHERE {clause} LIMIT 3",  # noqa: S608 - placeholders only
        [f"%{t}%" for t in tokens],
    )
    return [{"id": r["id"], "name": r["name"], "ingredients": r["ingredients"]} for r in rows]


def _why_not_offered(found: dict[str, Any], restrictions: list[str]) -> str:
    try:
        names = [str(i.get("name")) for i in json.loads(found["ingredients"]) if isinstance(i, dict)]
    except (ValueError, TypeError):
        names = []
    for restriction in restrictions:
        if ingredient_violations(restriction, names):
            return f"it does not fit your {restriction} setting"
    return "it was not among the best matches for what you have and your limits"


async def _wanted_note(
    asked: str,
    chosen: dict[str, Any],
    restrictions: list[str],
    candidate_ids: set[str],
    cuisine_words: frozenset[str] = frozenset(),
) -> str | None:
    """cuisine_words are the words of the cuisine or region the user also asked for: "Tunisian dinner" is the
    cuisine request, already judged where cuisine is, not a dish nobody has."""
    name, words = _recipe_text(chosen)
    tokens = list(dict.fromkeys(_tokens(asked, cuisine_words)))
    if not tokens:
        return None
    covered = [t for t in tokens if t in words]
    if len(covered) * 2 >= len(tokens) and covered:
        return None  # honoured: the recipe's name or ingredients hold what was asked for
    found = [f for f in await _collection_matches(tokens) if str(f["id"]) != str(chosen.get("recipe_id"))]
    sentence = f'You asked for "{asked}"; {name} is not that, so that request is not met.'
    if found:
        offered = [f for f in found if str(f["id"]) in candidate_ids]
        title = found[0]["name"]
        if offered:
            return sentence + f" {title} was considered but ranked lower."
        return sentence + f" The collection has {title}, but {_why_not_offered(found[0], restrictions)}."
    return sentence + " No recipe in the collection is called that."


def _mood_notes(mood: str, chosen: dict[str, Any]) -> list[str]:
    name, words = _recipe_text(chosen)
    notes: list[str] = []
    meal_type = str(chosen.get("meal_type") or "").lower()
    for taste, (ingredient_words, meal_types) in _TASTE_WORDS.items():
        if not re.search(rf"\b{taste}\b", mood.lower()):
            continue
        if words & ingredient_words or meal_type in meal_types:
            continue
        notes.append(
            f"You asked for something {taste}; nothing in {name} is {taste}, so that part is not met."
        )
    return notes


async def _cuisine_notes(state: MealSightState) -> list[str]:
    """What became of a cuisine the user named, when it was not simply honoured with a dish they can cook: the
    closest recipe of it with a buy list (nothing of it is cookable), or a different cuisine because none fits
    their restrictions. Says how thin the pool is, counted against the whole collection."""
    outcome = state.get("cuisine_outcome") or {}
    status, asked = outcome.get("status"), outcome.get("asked")
    if status not in ("uncookable", "empty") or not asked:
        return []
    filters = list(outcome.get("dietary_filters") or [])
    db = get_recipe_db()
    corpus = (await search_recipes(db, [], None, None, None, 1, [])).total_matched
    fits = (await search_recipes(db, filters, None, str(asked), None, 1, [])).total_matched
    anywhere = (
        fits if not filters else (await search_recipes(db, [], None, str(asked), None, 1, [])).total_matched
    )
    rules = "your dietary profile" if filters else "your request"
    if status == "empty":
        if anywhere == 0:
            return [
                f"You asked for {asked} cuisine, but the collection has no {asked} recipes, so this is the "
                "best dish you can cook now instead."
            ]
        return [
            f"You asked for {asked} cuisine. {anywhere} of {corpus} recipes are {asked}, but none fits "
            f"{rules}, so this is the best dish you can cook now instead."
        ]
    verb = "is" if fits == 1 else "are"
    fit = f" and fit{'s' if fits == 1 else ''} {rules}" if filters else ""
    pool = f"{'Only ' if fits <= THIN_POOL else ''}{fits} of {corpus} recipes {verb} {asked}{fit}."
    return [
        f"You asked for {asked} cuisine. Nothing {asked} that fits {rules} can be cooked from your pantry, "
        f"so this is the closest {asked} recipe, with what you would need to buy. {pool}"
    ]


def _nothing_picked_out_notes(state: MealSightState) -> list[str]:
    """A message that was read but yielded no constraint at all is said on the page, not dropped: the person
    typed or said something, so they are told it changed nothing. (A message that could not be read at all is
    a different, louder notice: perceive.assess_perception.)"""
    notes: list[str] = []
    typed = (state.get("text_input") or "").strip()
    text = state.get("text_result")
    if typed and text is not None and text.failure is None and not stated_anything(text):
        notes.append(
            f'You wrote "{_clip(typed)}", but nothing specific could be picked out of it, so it did not '
            "change the recommendation."
        )
    audio = state.get("audio_result")
    spoken = audio.raw_transcript.strip() if audio is not None else ""
    if audio is not None and spoken and audio.failure is None and not stated_anything(audio):
        notes.append(
            f'You said "{_clip(spoken)}", but nothing specific could be picked out of it, so it did not '
            "change the recommendation."
        )
    return notes


def _clip(text: str, limit: int = 120) -> str:
    one_line = " ".join(text.split())
    return one_line if len(one_line) <= limit else one_line[: limit - 1].rstrip() + "…"


async def request_notes(state: MealSightState) -> list[str]:
    """One sentence per thing the user asked for that did not get through as asked. Empty when everything
    was honoured. Never raises: a failure here must not cost the user their recommendation."""
    unified = state.get("unified_request")
    if unified is None:
        return []
    notes: list[str] = _nothing_picked_out_notes(state)
    blocked = set()
    for conflict in unified.conflicts_detected:
        if conflict.kind == "restriction":
            blocked.add(str(conflict.requested))
            notes.append(
                f'You asked for "{conflict.requested}", but your {conflict.blocked_by} setting rules it out '
                f"({conflict.reason}), so nothing containing it was considered."
            )
        else:
            notes.append(
                f"{conflict.field.replace('_', ' ')}: you said {conflict.audio_value!r} out loud but typed "
                f"{conflict.text_value!r}; went with {conflict.chosen_value!r}."
            )
    try:
        notes[:0] = await _cuisine_notes(state)  # the cuisine is the request that matters most: it goes first
    except Exception:
        logger.error("cuisine_note_failed", exc_info=True)
    stretched = state.get("cook_time_relaxed_to")
    stated = unified.stated_max_cook_time_minutes
    if stretched and stated and not (state.get("top_recommendation") or {}).get("available"):
        # The cookable result says this in its own reasoning; a closest-match result has none: said here.
        notes.append(
            f"You asked for {stated} minutes or less; nothing fit, so the limit was raised to "
            f"{stretched} minutes."
        )
    chosen = _chosen_entry(state)
    if chosen is None:
        return notes
    try:
        candidate_ids = {str(c.get("recipe_id")) for c in state.get("matched_recipes") or []}
        for asked in unified.wanted_foods:
            if asked in blocked:
                continue
            note = await _wanted_note(
                asked,
                chosen,
                unified.dietary_restrictions,
                candidate_ids,
                frozenset(re.findall(r"[a-z]+", str(unified.cuisine_preference or "").lower())),
            )
            if note:
                notes.append(note)
        if unified.mood_or_preference:
            notes.extend(_mood_notes(unified.mood_or_preference, chosen))
        pantry = {normalize_ingredient(n) for n in usable_pantry_names(state.get("pantry_items") or [])}
        for name in unified.use_up:
            if normalize_ingredient(name) not in pantry:
                notes.append(f"You asked to use up the {name}, but it is not in your pantry.")
            elif not use_up_status(chosen, name):
                notes.append(
                    f"You asked to use up the {name}; {chosen.get('name')} does not use it, so it stays "
                    "in your pantry."
                )
    except Exception:
        logger.error("request_audit_failed", exc_info=True)
    return notes
