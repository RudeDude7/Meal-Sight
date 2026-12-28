"""A request the user typed must reach the pipeline, and what it cannot honour must be named."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from mealsight.agent.reasoning_facts import compose_reasoning
from mealsight.agent.request_audit import _mood_notes, _wanted_note, request_notes
from mealsight.perception.fusion import merge_perceptions
from mealsight.perception.models import RawExtractedConstraints, TextPerception
from mealsight.perception.processor import _use_up, _wanted_foods
from mealsight.perception.prompt import build_extraction_prompt


def _text(**kwargs: object) -> TextPerception:
    base: dict[str, object] = {
        "servings": None,
        "max_cook_time_minutes": None,
        "dietary_restrictions": [],
        "cuisine_preference": None,
        "avoid_ingredients": [],
        "avoid_dishes": [],
        "mood_or_preference": None,
        "protein_preference": None,
        "occasion": None,
        "additional_context": None,
    }
    base.update(kwargs)
    return TextPerception(**base)  # type: ignore[arg-type]


def test_model_leftover_text_is_kept_as_a_wanted_food() -> None:
    raw = RawExtractedConstraints(additional_context="cheesy baked pasta with parmesan")
    assert _wanted_foods(raw) == ["cheesy baked pasta with parmesan"]
    both = RawExtractedConstraints(wanted_foods=["pierogi"], additional_context="pierogi")
    assert _wanted_foods(both) == ["pierogi"]


def test_use_up_is_canonicalised() -> None:
    assert _use_up(RawExtractedConstraints(use_up=["milk", "Milk"]), {}) == ["milk"]


def test_prompt_asks_for_the_new_fields() -> None:
    prompt = build_extraction_prompt("x")
    assert "wanted_foods" in prompt and "use_up" in prompt
    assert "creamy and sweet" in prompt  # a taste is a preference, not a leftover


def test_wanted_foods_and_use_up_reach_the_unified_request() -> None:
    unified = merge_perceptions(None, None, _text(wanted_foods=["pierogi"], use_up=["milk"]))
    assert unified.wanted_foods == ["pierogi"] and unified.use_up == ["milk"]
    assert unified.conflicts_detected == []


def test_a_forbidden_request_is_a_recorded_conflict() -> None:
    unified = merge_perceptions(
        None,
        None,
        _text(
            dietary_restrictions=["halal", "egg-free"],
            protein_preference="bacon",
            wanted_foods=["eggs and a splash of wine"],
        ),
    )
    by_request = {c.requested: c for c in unified.conflicts_detected}
    assert set(by_request) == {"eggs and a splash of wine", "bacon"}
    assert all(c.kind == "restriction" for c in unified.conflicts_detected)
    assert by_request["bacon"].blocked_by == "halal"
    assert by_request["eggs and a splash of wine"].blocked_by == "halal and egg-free"


def test_an_allowed_request_is_not_a_conflict() -> None:
    unified = merge_perceptions(None, None, _text(dietary_restrictions=["vegan"], wanted_foods=["lentils"]))
    assert unified.conflicts_detected == []


def _recipe(name: str, ingredients: list[str], **extra: object) -> dict[str, Any]:
    return {
        "recipe_id": "r1",
        "name": name,
        "matched_items": [{"name": n} for n in ingredients],
        "missing_items": [],
        **extra,
    }


def test_taste_notes_name_only_what_the_data_can_settle() -> None:
    savoury = _recipe("Boulangère Potatoes", ["potatoes", "onion", "stock"])
    notes = _mood_notes("something creamy and sweet", savoury)
    assert any("creamy" in n for n in notes) and any("sweet" in n for n in notes)
    assert _mood_notes("light", savoury) == []  # not checkable: nothing is claimed
    custard = _recipe("Custard Tart", ["cream", "sugar", "egg"])
    assert _mood_notes("something creamy and sweet", custard) == []


def test_a_dish_the_recipe_is_not_is_named_as_unmet(monkeypatch: pytest.MonkeyPatch) -> None:
    async def none_found(_tokens: list[str]) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr("mealsight.agent.request_audit._collection_matches", none_found)
    chosen = _recipe("Corba", ["lentils", "onion"])
    note = asyncio.run(_wanted_note("baked pasta with almonds", chosen, ["vegan"], set()))
    assert note is not None and "not met" in note and "Corba" in note
    assert asyncio.run(_wanted_note("lentils", chosen, ["vegan"], set())) is None  # honoured


def test_use_up_reaches_the_freshness_reasoning() -> None:
    recipe = _recipe("Rice Pudding", ["milk", "rice"], cuisine="British", cook_time_minutes=30)
    unified = merge_perceptions(None, None, _text(use_up=["milk"]))
    out = compose_reasoning(
        recipe,
        unified=unified,
        expiring_items=[],
        waste_candidates=[],
        user_profile={},
        meal_history=[],
        context_signals={},
        pantry_names=["milk", "rice"],
    )
    assert "use up the milk: this recipe uses it" in out["freshness_reasoning"]["reasoning"]
    other = compose_reasoning(
        _recipe("Corba", ["lentils"]),
        unified=unified,
        expiring_items=[],
        waste_candidates=[],
        user_profile={},
        meal_history=[],
        context_signals={},
        pantry_names=["milk"],
    )
    assert "does not use it" in other["freshness_reasoning"]["reasoning"]


def test_conflicts_are_in_the_notes_even_with_nothing_recommended() -> None:
    unified = merge_perceptions(None, None, _text(dietary_restrictions=["halal"], protein_preference="bacon"))
    notes = asyncio.run(request_notes({"unified_request": unified}))  # type: ignore[typeddict-item]
    assert len(notes) == 1 and "halal" in notes[0] and "bacon" in notes[0]
