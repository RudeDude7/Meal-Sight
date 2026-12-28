"""merge_perceptions — combines a VisionPerception, an AudioPerception,
and a TextPerception (any of which may be absent) into one
UnifiedMealRequest.

Deliberately free of database access: no ingredient re-canonicalization
against the real synonym table happens here (every ingredient name
arriving at this module has already been canonicalized once, inside
analyze_fridge_photo / analyze_voice_memo / analyze_text_input
themselves) — the one place this module still needs to compare names
across modalities (matching an audio/text-mentioned protein against
what vision actually saw) used mealsight.matching.normalize_ingredient
alone, which is pure Python with no I/O, deliberately stopping short of
resolve_canonical's synonym-table lookup. A wanted protein is no longer
treated as an on-hand ingredient at all (see _build_available_ingredients),
so that comparison no longer exists.

Synchronous and pure: nothing in this module awaits anything or reaches
a database, by design.
"""

from __future__ import annotations

from mealsight.matching.normalize import normalize_ingredient
from mealsight.perception.dietary import normalize_dietary_restriction
from mealsight.perception.models import (
    AudioPerception,
    AvailableIngredient,
    DetectedConflict,
    FreshnessAlert,
    ModalityName,
    TextPerception,
    UnifiedMealRequest,
    VisionPerception,
)
from mealsight.user_intelligence.models import UserProfile

# Only "fresh" (case-insensitively) counts as a clean freshness
# observation; anything else the model actually reported (a real
# observation, never invented — see IdentifiedItem's own docstring)
# becomes a freshness alert.
_CLEAN_FRESHNESS = "fresh"

# A photographed item that breaks a stated restriction is kept and annotated (recipe filtering
# excludes it, not perception). Whether it breaks one is a DIETARY question, so it is answered by the
# dietary lexicon (mealsight.matching.diet.ingredient_violations: the same rules that generate the
# recipe tags and filter the substitutes), from the item's NAME. It used to be decided from the pantry
# CATEGORY, a shelving taxonomy in which almond milk correctly sits with milk; a dairy-free user
# photographing almond milk was told it conflicted.

# Non-orderable string fields: when audio and text both state a
# different value, there's no "smaller" or "more restrictive" one to
# pick, so text wins (typed input is more deliberate than speech) and
# the disagreement is still recorded.
_TEXT_PREFERRED_FIELDS: tuple[str, ...] = (
    "cuisine_preference",
    "protein_preference",
    "occasion",
    "mood_or_preference",
)


def _dietary_conflict_note(item_name: str, dietary_restrictions: list[str]) -> str | None:
    # Local import: matching.diet imports perception.dietary, whose package imports this module.
    from mealsight.matching.diet import ingredient_violations

    for restriction in dietary_restrictions:
        if ingredient_violations(restriction, [item_name]):
            return (
                f'This item conflicts with the stated "{restriction}" restriction — kept in '
                "available_ingredients; recipe filtering excludes it, not perception."
            )
    return None


def profile_dietary_restrictions(user_profile: UserProfile | None) -> list[str]:
    """The restrictions saved on the profile, in the same normalized vocabulary a stated restriction ends up
    in. A phrase the vocabulary does not recognize is kept (hyphenated), never dropped: downstream it is
    classified as unenforced and disclosed, exactly like a stated one."""
    if user_profile is None:
        return []
    out: list[str] = []
    for raw in user_profile.dietary_restrictions:
        normalized = normalize_dietary_restriction(raw) or raw.strip().lower().replace("_", "-").replace(
            " ", "-"
        )
        if normalized and normalized not in out:
            out.append(normalized)
    return out


def _build_available_ingredients(
    vision: VisionPerception | None,
    audio: AudioPerception | None,
    text: TextPerception | None,
    saved_restrictions: list[str] | None = None,
) -> tuple[list[AvailableIngredient], list[FreshnessAlert], list[str]]:
    dietary_restrictions = _union_preserving_order(
        audio.dietary_restrictions if audio else [],
        text.dietary_restrictions if text else [],
        saved_restrictions or [],
    )

    available: list[AvailableIngredient] = []
    freshness_alerts: list[FreshnessAlert] = []
    vision_names_normalized: set[str] = set()

    if vision is not None:
        for item in vision.identified_items:
            normalized_name = normalize_ingredient(item.name)
            vision_names_normalized.add(normalized_name)
            note = _dietary_conflict_note(item.name, dietary_restrictions)
            available.append(
                AvailableIngredient(
                    name=item.name,
                    verified=True,
                    source="vision",
                    quantity=item.quantity,
                    unit=item.unit,
                    category=item.category,
                    freshness=item.freshness,
                    note=note,
                )
            )
            if item.freshness is not None and item.freshness.strip().lower() != _CLEAN_FRESHNESS:
                freshness_alerts.append(FreshnessAlert(name=item.name, freshness=item.freshness))

    # What the speaker says they HAVE (ingredients_on_hand) is evidence about
    # the pantry, so it reaches matching, marked unverified: mentioned, not
    # seen. protein_preference is what they WANT and is deliberately never
    # added here: doing so made "anything with chicken" put chicken in the
    # pantry and every chicken recipe cookable.
    mentionable_sources: tuple[
        tuple[ModalityName, AudioPerception | None], tuple[ModalityName, TextPerception | None]
    ] = (("audio", audio), ("text", text))
    for source, perception in mentionable_sources:
        if perception is None:
            continue
        for mentioned in perception.ingredients_on_hand:
            normalized_candidate = normalize_ingredient(mentioned)
            if not normalized_candidate or normalized_candidate in vision_names_normalized:
                continue
            vision_names_normalized.add(normalized_candidate)
            available.append(
                AvailableIngredient(
                    name=normalized_candidate,
                    verified=False,
                    source=source,
                    note=(
                        f"Mentioned by {source} but not seen in the photo — "
                        "the user may know about something off-camera."
                        if vision is not None
                        else f"Mentioned in the {source} input; no photo was sent, so nothing confirms it."
                    ),
                )
            )

    return available, freshness_alerts, dietary_restrictions


def _restriction_conflicts(
    wanted_foods: list[str], protein_preference: str | None, dietary_restrictions: list[str]
) -> list[DetectedConflict]:
    """What the user asked for that their own restrictions rule out. The restriction always wins (search
    excludes it either way); this only makes sure the request is not refused in silence. Free text a model
    could not file ("wants eggs and a splash of wine") is checked as a whole phrase: a restriction's terms
    are found inside it."""
    # Local import: matching.diet imports perception.dietary, whose package imports this module.
    from mealsight.matching.diet import ingredient_violations

    asked = [*wanted_foods]
    if protein_preference and protein_preference not in asked:
        asked.append(protein_preference)
    found: list[DetectedConflict] = []
    for request in asked:
        blocked: list[tuple[str, str]] = []
        for restriction in dietary_restrictions:
            for hit in ingredient_violations(restriction, [request])[:1]:
                blocked.append((hit.split(" (")[0], restriction))
        if blocked:
            found.append(
                DetectedConflict(
                    field="wanted_food",
                    kind="restriction",
                    requested=request,
                    blocked_by=" and ".join(dict.fromkeys(r for _, r in blocked)),
                    reason="; ".join(f"{term} is not {restriction}" for term, restriction in blocked),
                )
            )
    return found


def _union_preserving_order(*lists: list[str]) -> list[str]:
    merged: list[str] = []
    for values in lists:
        for value in values:
            if value not in merged:
                merged.append(value)
    return merged


def _merge_restrictive_numeric(
    field: str, audio_value: int | None, text_value: int | None, conflicts: list[DetectedConflict]
) -> int | None:
    if audio_value is not None and text_value is not None and audio_value != text_value:
        chosen = min(audio_value, text_value)
        conflicts.append(
            DetectedConflict(
                field=field,
                audio_value=audio_value,
                text_value=text_value,
                chosen_value=chosen,
                reason=f"Took the more restrictive (lower) value for {field}.",
            )
        )
        return chosen
    return audio_value if audio_value is not None else text_value


def _merge_text_preferred_string(
    field: str, audio_value: str | None, text_value: str | None, conflicts: list[DetectedConflict]
) -> str | None:
    if audio_value is not None and text_value is not None and audio_value != text_value:
        conflicts.append(
            DetectedConflict(
                field=field,
                audio_value=audio_value,
                text_value=text_value,
                chosen_value=text_value,
                reason=f"{field} is not an orderable field — preferred text over audio (typed input "
                "is more deliberate than speech).",
            )
        )
        return text_value
    return text_value if text_value is not None else audio_value


def merge_perceptions(
    vision: VisionPerception | None,
    audio: AudioPerception | None,
    text: TextPerception | None,
    user_profile: UserProfile | None = None,
) -> UnifiedMealRequest:
    """Combines up to three perception results into one
    UnifiedMealRequest. Pass None for any modality that wasn't gathered
    at all — modalities_received records exactly which of the three
    arguments were non-None, regardless of whether that modality's own
    perception ended up empty (a real "nothing to report" result and a
    gracefully-degraded failure result look identical from here; the
    caller is what actually knows whether a modality was attempted).

    Raises ValueError if vision, audio, and text are all None — at
    least one modality must be present.

    Merge rules, in full:
      - available_ingredients comes from vision alone, PLUS any
        ingredients_on_hand audio or text said they have that vision never
        saw — added flagged verified=False with an explanatory note, never
        silently dropped and never silently treated as confirmed. A wanted
        protein (protein_preference) is NOT added: it is not possession.
      - dietary_restrictions union across audio, text AND the saved profile;
        avoid_ingredients/avoid_dishes union across audio and text, deduplicated (both are already
        canonicalized/normalized by the time they reach this module).
      - servings and max_cook_time_minutes: when audio and text both
        state a value and they differ, the LOWER (more restrictive)
        one wins, and the collision is recorded in conflicts_detected
        with both original values. Unspecified by both falls back to
        user_profile.household_size / .preferred_cook_time_minutes
        when a profile was given, otherwise stays null. A protein stated by
        neither falls back to user_profile.protein_preference.
      - cuisine_preference, protein_preference, occasion, and mood_or_
        preference are non-orderable strings: a collision between
        audio and text prefers text (typed input is more deliberate
        than speech) and is still recorded.
      - Nothing is ever removed from available_ingredients because of
        a dietary restriction — see UnifiedMealRequest's own docstring.
    """
    if vision is None and audio is None and text is None:
        raise ValueError("merge_perceptions requires at least one modality; all three were None.")

    modalities_received: list[ModalityName] = []
    if vision is not None:
        modalities_received.append("vision")
    if audio is not None:
        modalities_received.append("audio")
    if text is not None:
        modalities_received.append("text")

    # A restriction saved on the profile is a restriction like any other: it is unioned with what this
    # request states, before anything downstream (search, ingredient rules, substitutes, the explanation)
    # looks at it. (Until it was, a saved nut-free allergy was stored correctly and then never applied.)
    saved_restrictions = profile_dietary_restrictions(user_profile)
    available_ingredients, freshness_alerts, dietary_restrictions = _build_available_ingredients(
        vision, audio, text, saved_restrictions
    )

    avoid_ingredients = _union_preserving_order(
        audio.avoid_ingredients if audio else [], text.avoid_ingredients if text else []
    )
    avoid_dishes = _union_preserving_order(
        audio.avoid_dishes if audio else [], text.avoid_dishes if text else []
    )

    conflicts: list[DetectedConflict] = []

    servings = _merge_restrictive_numeric(
        "servings", audio.servings if audio else None, text.servings if text else None, conflicts
    )
    max_cook_time_minutes = _merge_restrictive_numeric(
        "max_cook_time_minutes",
        audio.max_cook_time_minutes if audio else None,
        text.max_cook_time_minutes if text else None,
        conflicts,
    )

    saved = set(user_profile.stored_fields) if user_profile is not None else set()
    servings_is_default = servings_from_profile = False
    if servings is None and user_profile is not None:
        servings = user_profile.household_size
        servings_from_profile = "household_size" in saved
        servings_is_default = not servings_from_profile
    max_cook_time_is_default = False
    max_cook_time_is_factory_default = False
    if max_cook_time_minutes is None and user_profile is not None:
        max_cook_time_minutes = user_profile.preferred_cook_time_minutes
        max_cook_time_is_default = True
        max_cook_time_is_factory_default = "preferred_cook_time_minutes" not in saved

    cuisine_preference = _merge_text_preferred_string(
        "cuisine_preference",
        audio.cuisine_preference if audio else None,
        text.cuisine_preference if text else None,
        conflicts,
    )
    protein_preference = _merge_text_preferred_string(
        "protein_preference",
        audio.protein_preference if audio else None,
        text.protein_preference if text else None,
        conflicts,
    )
    protein_preference_is_default = False
    if protein_preference is None and user_profile is not None and user_profile.protein_preference:
        # Reaches ranking through the same path as a stated protein; a stated one always wins.
        protein_preference = user_profile.protein_preference
        protein_preference_is_default = True
    occasion = _merge_text_preferred_string(
        "occasion", audio.occasion if audio else None, text.occasion if text else None, conflicts
    )
    mood_or_preference = _merge_text_preferred_string(
        "mood_or_preference",
        audio.mood_or_preference if audio else None,
        text.mood_or_preference if text else None,
        conflicts,
    )

    wanted_foods = _union_preserving_order(
        audio.wanted_foods if audio else [], text.wanted_foods if text else []
    )
    use_up = _union_preserving_order(audio.use_up if audio else [], text.use_up if text else [])
    conflicts.extend(_restriction_conflicts(wanted_foods, protein_preference, dietary_restrictions))

    return UnifiedMealRequest(
        wanted_foods=wanted_foods,
        use_up=use_up,
        available_ingredients=available_ingredients,
        freshness_alerts=freshness_alerts,
        servings=servings,
        max_cook_time_minutes=max_cook_time_minutes,
        max_cook_time_is_default=max_cook_time_is_default,
        max_cook_time_is_factory_default=max_cook_time_is_factory_default,
        servings_is_default=servings_is_default,
        servings_from_profile=servings_from_profile,
        protein_preference_is_default=protein_preference_is_default,
        restrictions_from_profile=[r for r in saved_restrictions if r in dietary_restrictions],
        dietary_restrictions=dietary_restrictions,
        cuisine_preference=cuisine_preference,
        avoid_ingredients=avoid_ingredients,
        avoid_dishes=avoid_dishes,
        mood_or_preference=mood_or_preference,
        protein_preference=protein_preference,
        occasion=occasion,
        modalities_received=modalities_received,
        conflicts_detected=conflicts,
    )
