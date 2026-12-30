"""Typed shapes for the vision and audio perception layers.

Both follow the identical two-schema split: a Raw* shape is what a
model is actually asked to produce and validated against, and the
final shape is what analyze_fridge_photo / analyze_voice_memo actually
return, with everything that's derived or normalized locally (never
by the model) filled in afterward.

RawIdentifiedItem/RawVisionPerception is what the vision model itself
produces — no category field, because the model is never asked for one
at all. IdentifiedItem/VisionPerception is what analyze_fridge_photo
returns, with category filled in locally (mealsight.pantry.category.
resolve_category) — see mealsight.perception.processor.

RawExtractedConstraints is what the text extraction model produces from
a transcript or a typed message — dietary_restrictions and avoid_
ingredients both still in whatever loose phrasing the model used.
AudioPerception is what analyze_voice_memo returns: raw_transcript
added, dietary_restrictions normalized to DIETARY_RESTRICTION_
VOCABULARY, and avoid_ingredients canonicalized through mealsight.
matching. TextPerception is analyze_text_input's own return shape —
identical fields to AudioPerception minus raw_transcript, since typed
text has no separate "transcript" step to preserve. See mealsight.
perception.processor for both.

UnifiedMealRequest and its supporting shapes (AvailableIngredient,
FreshnessAlert, DetectedConflict) are what mealsight.perception.fusion.
merge_perceptions produces by combining a VisionPerception, an
AudioPerception, and a TextPerception (any of which may be absent) into
one request a recipe recommendation could actually act on.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

Confidence = Literal["high", "medium", "low"]


class RawIdentifiedItem(BaseModel):
    """One item exactly as the model reports it — name, quantity, unit,
    freshness, and confidence, never category."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None = None
    unit: str | None = None
    freshness: str | None = None
    confidence: Confidence


class RawVisionPerception(BaseModel):
    """The model's raw JSON response, before category is derived
    locally and every name is normalized/canonicalized."""

    model_config = ConfigDict(frozen=True)

    identified_items: list[RawIdentifiedItem]
    total_items_found: int
    photo_quality: str
    notes: str | None = None


class IdentifiedItem(BaseModel):
    """One post-processed item: name normalized and canonicalized
    through mealsight.matching, category derived locally (never from
    the model), quantity/unit/freshness passed through unchanged from
    what the model reported — null stays null, never guessed at."""

    model_config = ConfigDict(frozen=True)

    name: str
    quantity: float | None
    unit: str | None
    category: str
    freshness: str | None
    confidence: Confidence
    # What the model wrote, before any cleaning. `uncertain` is true when that text was hedged.
    # `corrected_from` is set when the name shown is a remembered correction of that text (see
    # mealsight.pantry.aliases).
    vision_text: str | None = None
    uncertain: bool = False
    corrected_from: str | None = None


# Why a modality produced nothing, when it did not simply find nothing. None means it was read.
#   credentials  the provider rejected its API key (a configuration problem, not the user's doing)
#   unavailable  the provider could not be reached or its answer could not be used
#   rejected     the input itself was refused before any call (too large, not a photo, not audio)
#   no_speech    the audio held no speech, so it was not transcribed (see mealsight.perception.speech)
#   partial      audio only: transcribed, but its constraints could not be extracted, so only the words
# are used
PerceptionFailure = Literal["credentials", "unavailable", "rejected", "no_speech", "partial"]


class VisionPerception(BaseModel):
    """What analyze_fridge_photo returns. An empty identified_items list
    with total_items_found=0 is a normal, valid result — both when the
    model genuinely found nothing, and (see mealsight.perception.
    processor's graceful-degradation path) when the photo was rejected
    or the provider call failed; notes explains which."""

    model_config = ConfigDict(frozen=True)

    identified_items: list[IdentifiedItem]
    total_items_found: int
    photo_quality: str
    notes: str | None
    failure: PerceptionFailure | None = None


class RawExtractedConstraints(BaseModel):
    """What the extraction model (settings.EXTRACTION_MODEL) is asked to
    produce from a transcript — every field but is optional, since a
    real voice memo typically states only some of these. dietary_
    restrictions and avoid_ingredients are still in whatever loose
    phrasing the model used; normalization/canonicalization happens
    afterward, never here."""

    model_config = ConfigDict(frozen=True)

    servings: int | None = None
    max_cook_time_minutes: int | None = None
    dietary_restrictions: list[str] = []
    cuisine_preference: str | None = None
    avoid_ingredients: list[str] = []
    avoid_dishes: list[str] = []
    mood_or_preference: str | None = None
    protein_preference: str | None = None
    # Foods the speaker says they HAVE ("there's salmon in the freezer").
    # Distinct from protein_preference / wanted ingredients, which are what
    # they WANT and say nothing about what is on hand.
    ingredients_on_hand: list[str] = []
    # What the speaker WANTS to eat: a dish ("pierogi", "baked pasta"), an ingredient ("with almonds"), or a
    # food the speaker named. A request that has no other field must still land somewhere the pipeline reads.
    wanted_foods: list[str] = []
    # Foods they have and want finished ("use up the milk"): a priority, not just possession.
    use_up: list[str] = []
    occasion: str | None = None
    additional_context: str | None = None


class ExtractionAnswer(RawExtractedConstraints):
    """What the extraction model is ASKED to return: the constraints, plus one field that is required.

    Every constraint is optional (a request often states few), so `{}` and another question's JSON both pass
    as "extracted nothing" and a request that was never read looks the same as one that asked for nothing
    specific. `request_summary` is the marker that tells them apart: a model that read the message writes a
    sentence about it (an empty string when it asked for nothing specific), and an answer without it is not
    an answer to THIS question, so it is refused like any other wrong-shaped one (one repair retry, then the
    perception reports the service as unavailable and the user is told their message was not used)."""

    request_summary: str


class AudioPerception(BaseModel):
    """What analyze_voice_memo returns. raw_transcript is the only field
    that's never empty on a genuine success — every other field is null
    or an empty list when the memo simply never mentioned it, which is
    the normal, expected case for most fields on most memos, not a
    failure signal.

    On graceful degradation (mealsight.perception.processor's own
    never-raises guarantee): a transcription failure returns
    raw_transcript="" with every constraint field at its empty default;
    an extraction failure on an otherwise-successful transcript returns
    the real raw_transcript with every constraint field still at its
    empty default. additional_context carries the explanatory note for
    either case — the same role VisionPerception.notes plays, reusing
    this schema's own existing free-text field rather than adding one
    beyond what this phase's task actually specified."""

    model_config = ConfigDict(frozen=True)

    raw_transcript: str
    servings: int | None
    max_cook_time_minutes: int | None
    dietary_restrictions: list[str]
    cuisine_preference: str | None
    avoid_ingredients: list[str]
    avoid_dishes: list[str]
    mood_or_preference: str | None
    protein_preference: str | None
    occasion: str | None
    additional_context: str | None
    ingredients_on_hand: list[str] = []
    wanted_foods: list[str] = []
    use_up: list[str] = []
    failure: PerceptionFailure | None = None


class TextPerception(BaseModel):
    """What analyze_text_input returns — the same fields as
    AudioPerception except raw_transcript: typed text has no separate
    transcription step to preserve, so there's nothing analogous to
    keep on an extraction failure (mealsight.perception.processor's own
    graceful-degradation path for this one just returns every field at
    its empty default with additional_context explaining why)."""

    model_config = ConfigDict(frozen=True)

    servings: int | None
    max_cook_time_minutes: int | None
    dietary_restrictions: list[str]
    cuisine_preference: str | None
    avoid_ingredients: list[str]
    avoid_dishes: list[str]
    mood_or_preference: str | None
    protein_preference: str | None
    occasion: str | None
    additional_context: str | None
    ingredients_on_hand: list[str] = []
    wanted_foods: list[str] = []
    use_up: list[str] = []
    failure: PerceptionFailure | None = None


def stated_anything(result: AudioPerception | TextPerception) -> bool:
    """Did the person state ANY constraint that was picked out of what they said or typed? False means the
    message was read and nothing in it could be applied (the page says so: agent/request_audit.py)."""
    return any(
        [
            result.servings is not None,
            result.max_cook_time_minutes is not None,
            result.dietary_restrictions,
            result.cuisine_preference is not None,
            result.avoid_ingredients,
            result.avoid_dishes,
            result.mood_or_preference is not None,
            result.protein_preference is not None,
            result.occasion is not None,
            result.ingredients_on_hand,
            result.wanted_foods,
            result.use_up,
        ]
    )


ModalityName = Literal["vision", "audio", "text"]


class AvailableIngredient(BaseModel):
    """One ingredient mealsight.perception.fusion.merge_perceptions
    considers available. verified=True means it was actually seen in
    the photo (source="vision", with the full detail VisionPerception
    reported); verified=False means only audio or text named it
    (source="audio"/"text") and it was never confirmed in the photo —
    quantity/unit/category/freshness are all null for an unverified
    entry, since nothing actually observed them. note explains
    whichever of those two situations applies, or names a dietary-
    restriction conflict this ingredient has (kept anyway — see
    UnifiedMealRequest's own docstring on why perception never removes
    pantry items)."""

    model_config = ConfigDict(frozen=True)

    name: str
    verified: bool
    source: ModalityName
    quantity: float | None = None
    unit: str | None = None
    category: str | None = None
    freshness: str | None = None
    note: str | None = None


class FreshnessAlert(BaseModel):
    """One vision-identified item whose reported freshness observation
    was anything other than a plain "fresh" — e.g. "wilted", "moldy" —
    surfaced separately from available_ingredients so an agent can
    flag it without having to scan every ingredient's own freshness
    field itself."""

    model_config = ConfigDict(frozen=True)

    name: str
    freshness: str


class DetectedConflict(BaseModel):
    """One place the request could not be taken as stated, always recorded so the page can say so.

    kind "modality": audio and text disagreed on one field and merge_perceptions picked one value
    (more-restrictive-wins for orderable numeric fields, prefer-text for the rest). audio_value, text_value
    and chosen_value are what was said and what was kept.
    kind "restriction": the user asked for something their own dietary restrictions rule out (bacon on a
    halal profile). requested is the food asked for, blocked_by the restriction that rules it out; the
    restriction wins, the request is not met."""

    model_config = ConfigDict(frozen=True)

    field: str
    audio_value: int | str | None = None
    text_value: int | str | None = None
    chosen_value: int | str | None = None
    reason: str
    kind: Literal["modality", "restriction"] = "modality"
    requested: str | None = None
    blocked_by: str | None = None


class UnifiedMealRequest(BaseModel):
    """What mealsight.perception.fusion.merge_perceptions returns:
    every perceived signal from up to three input modalities, combined
    into one request. available_ingredients NEVER has anything removed
    from it because of a stated dietary restriction — a milk item stays
    in available_ingredients even when dietary_restrictions includes
    "dairy-free", with a note on that entry instead. Recipe filtering
    (a later phase, not this one) is what actually excludes a
    restricted ingredient from a recommendation; perception's only job
    is to report what's true (what's really in the fridge) and what
    was asked for (what the user said), not to pre-filter one against
    the other."""

    model_config = ConfigDict(frozen=True)

    available_ingredients: list[AvailableIngredient]
    freshness_alerts: list[FreshnessAlert]
    servings: int | None
    max_cook_time_minutes: int | None
    dietary_restrictions: list[str]
    cuisine_preference: str | None
    avoid_ingredients: list[str]
    avoid_dishes: list[str]
    mood_or_preference: str | None
    protein_preference: str | None
    occasion: str | None
    modalities_received: list[ModalityName]
    conflicts_detected: list[DetectedConflict]
    # What the user said they want to eat (dishes, ingredients) and what they asked to use up. Read by the
    # reasoning prompt and by the audit that says, on the result, whether each was honoured.
    wanted_foods: list[str] = []
    use_up: list[str] = []
    # True when max_cook_time_minutes was filled from the user profile's
    # default because the user stated no time. A stated limit is a
    # constraint; a profile default only exists so a request with no stated
    # time still gets a sensible answer, so it ranks and never excludes.
    max_cook_time_is_default: bool = False
    # True when no cook-time preference was ever saved: the number is the app's own default, used to rank,
    # and must not be described as the user's.
    max_cook_time_is_factory_default: bool = False
    # servings came from nothing the user said or saved (1 was assumed) / from the saved household size.
    servings_is_default: bool = False
    servings_from_profile: bool = False
    # True when protein_preference came from the saved profile because the request stated none.
    protein_preference_is_default: bool = False
    # Restrictions in dietary_restrictions that came from the saved profile (a subset of it), for disclosure.
    restrictions_from_profile: list[str] = []

    @property
    def unenforced_restrictions(self) -> list[str]:
        """Stated restrictions the system cannot check (see mealsight.matching.diet.UNENFORCED).
        They are disclosed to the user, never silently dropped."""
        from mealsight.matching.diet import split_restrictions

        return split_restrictions(self.dietary_restrictions).unenforced

    @property
    def stated_max_cook_time_minutes(self) -> int | None:
        """The cook-time limit the user actually stated, else None."""
        return None if self.max_cook_time_is_default else self.max_cook_time_minutes
