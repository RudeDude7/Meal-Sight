"""A failed modality is visible on the result, and a request nothing of which could be used is refused.

Found 2026-12-26: a bad provider key dropped the failed modality and returned "complete" with the only
trace in a collapsed list of steps; "a quick vegetarian pasta dinner" came back as carbonara; an audio-only
request with a bad key got a generic recommendation as if the user had said nothing; silence became
"Thank you."
"""

from __future__ import annotations

from mealsight.agent.nodes.perceive import assess_perception
from mealsight.perception.models import AudioPerception, PerceptionFailure, TextPerception, VisionPerception


def _text(failure: PerceptionFailure | None = None, note: str | None = None) -> TextPerception:
    return TextPerception(
        servings=None,
        max_cook_time_minutes=None,
        dietary_restrictions=[],
        cuisine_preference=None,
        avoid_ingredients=[],
        avoid_dishes=[],
        mood_or_preference=None,
        protein_preference=None,
        occasion=None,
        additional_context=note,
        failure=failure,
    )


def _audio(failure: PerceptionFailure | None = None, transcript: str = "") -> AudioPerception:
    return AudioPerception(
        raw_transcript=transcript,
        servings=None,
        max_cook_time_minutes=None,
        dietary_restrictions=[],
        cuisine_preference=None,
        avoid_ingredients=[],
        avoid_dishes=[],
        mood_or_preference=None,
        protein_preference=None,
        occasion=None,
        additional_context=None,
        failure=failure,
    )


def _vision(failure: PerceptionFailure | None = None, note: str | None = None) -> VisionPerception:
    return VisionPerception(
        identified_items=[], total_items_found=0, photo_quality="unknown", notes=note, failure=failure
    )


def test_everything_read_gives_no_notice_and_no_refusal() -> None:
    notices, refusal = assess_perception(
        vision=None, audio=None, text=_text(), supplied={"vision": False, "audio": False, "text": True}
    )
    assert notices == [] and refusal is None


def test_a_photo_that_simply_showed_no_food_is_not_a_failure() -> None:
    notices, refusal = assess_perception(
        vision=_vision(note="no food"), audio=None, text=None, supplied={"vision": True}
    )
    assert notices == [] and refusal is None


def test_one_failed_modality_is_said_on_the_result_and_the_rest_continue() -> None:
    notices, refusal = assess_perception(
        vision=None,
        audio=_audio("credentials"),
        text=_text(),
        supplied={"vision": False, "audio": True, "text": True},
    )
    assert refusal is None
    assert len(notices) == 1
    assert "voice memo could not be read" in notices[0] and "rejected its credentials" in notices[0]
    assert "configuration problem, not something you did" in notices[0]


def test_audio_only_with_no_speech_is_refused_with_the_reason() -> None:
    notices, refusal = assess_perception(
        vision=None, audio=_audio("no_speech"), text=None, supplied={"audio": True}
    )
    assert notices == []
    assert refusal is not None and refusal.startswith("I couldn't use what you sent.")
    assert "No speech was detected in your voice memo" in refusal


def test_audio_only_with_a_rejected_key_is_refused_not_answered_generically() -> None:
    _, refusal = assess_perception(
        vision=None, audio=_audio("credentials"), text=None, supplied={"audio": True}
    )
    assert refusal is not None and "speech-to-text service rejected its credentials" in refusal


def test_text_only_that_could_not_be_read_is_refused_and_says_the_request_was_not_used() -> None:
    _, refusal = assess_perception(
        vision=None, audio=None, text=_text("unavailable"), supplied={"text": True}
    )
    assert refusal is not None and "language service is unavailable" in refusal


def test_text_that_failed_beside_a_photo_that_worked_says_the_recommendation_ignores_what_was_typed() -> None:
    notices, refusal = assess_perception(
        vision=_vision(),
        audio=None,
        text=_text("unavailable"),
        supplied={"vision": True, "text": True},
    )
    assert refusal is None
    assert "does not reflect what you typed" in notices[0]


def test_a_voice_memo_whose_details_could_not_be_extracted_is_still_used_and_says_so() -> None:
    notices, refusal = assess_perception(
        vision=None, audio=_audio("partial", "vegetarian pasta"), text=None, supplied={"audio": True}
    )
    assert refusal is None and "only its words were used" in notices[0]


def test_a_step_that_failed_unexpectedly_counts_as_unavailable() -> None:
    _, refusal = assess_perception(vision=None, audio=None, text=None, supplied={"text": True})
    assert refusal is not None and "language service is unavailable" in refusal


def test_nothing_supplied_is_not_a_refusal_here() -> None:
    # An empty request is refused earlier (validate_input); this only judges what was supplied.
    assert assess_perception(vision=None, audio=None, text=None, supplied={}) == ([], None)
