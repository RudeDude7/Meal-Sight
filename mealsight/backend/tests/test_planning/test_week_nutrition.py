"""The weekly nutrition summary: a floor is never presented as a total."""

from __future__ import annotations

from typing import Any

from mealsight.planning.week_nutrition import EatingDay, summarize_week


def _n(calories: float, covered: int = 10, total: int = 10) -> dict[str, Any]:
    return {
        "calories": calories,
        "protein_g": 10.0,
        "carbs_g": 20.0,
        "fat_g": 5.0,
        "fiber_g": 2.0,
        "sodium_mg": 300.0,
        "ingredients_covered": covered,
        "ingredients_total": total,
    }


def _day(i: int, data: dict[str, Any] | None, leftover: bool = False) -> EatingDay:
    return EatingDay(f"2026-12-{14 + i}", f"Dish {i}", leftover, data)


def test_every_day_complete_gives_exact_totals_and_a_plain_note() -> None:
    week = summarize_week([_day(0, _n(500)), _day(1, _n(700))])
    assert week["confidence"] == "complete"
    assert week["total_calories"] == 1200 and week["average_per_complete_day"]["calories"] == 600
    assert "all 2 eating days" in week["coverage_note"]


def test_a_leftover_day_is_a_second_eating_day_and_not_a_second_cook() -> None:
    sunday = _n(600)
    week = summarize_week([_day(0, sunday), _day(1, sunday, leftover=True), _day(2, _n(400))])
    assert week["eating_days"] == 3 and week["cooking_days"] == 2
    assert week["total_calories"] == 1600  # Sunday's 600 counted on both days it is eaten


def test_mostly_covered_days_are_a_floor_labelled_at_least() -> None:
    week = summarize_week([_day(0, _n(500)), _day(1, _n(500)), _day(2, _n(300, 8, 10)), _day(3, _n(500))])
    assert week["confidence"] == "partial"
    assert week["complete_days"] == 3 and week["partial_days"] == 1
    assert week["coverage_note"].startswith("At least these amounts")
    assert "higher" in week["coverage_note"]


def test_a_week_of_mixed_coverage_is_a_lower_bound_over_the_days_that_can_be_measured() -> None:
    days = [
        _day(0, _n(500)),
        _day(1, _n(800)),
        _day(2, _n(300, 4, 10)),
        _day(3, None),
        _day(4, _n(200, 2, 10)),
    ]
    week = summarize_week(days)
    assert week["confidence"] == "partial"
    assert (week["complete_days"], week["partial_days"], week["no_data_days"]) == (2, 2, 1)
    assert week["coverage_note"].startswith(
        "At least these amounts, across the 4 of 5 eating days we could measure."
    )
    assert "2 of those are only partly covered" in week["coverage_note"]
    assert week["total_calories"] == 500 + 800 + 300 + 200
    assert week["average_per_complete_day"]["calories"] == 650  # (500 + 800) / 2, not / 5


def test_no_complete_day_still_gives_a_floor_and_no_average() -> None:
    week = summarize_week([_day(0, _n(300, 3, 10)), _day(1, None)])
    assert week["confidence"] == "partial" and week["average_per_complete_day"] is None
    assert week["total_calories"] == 300
    assert "across the 1 of 2 eating days we could measure" in week["coverage_note"]
    assert "no nutrition data" in week["coverage_note"]


def test_the_per_day_list_says_which_days_are_thin() -> None:
    week = summarize_week([_day(0, _n(500)), _day(1, _n(1, 3, 10)), _day(2, None)])
    assert [d["coverage_pct"] for d in week["days"]] == [100, 30, None]


def test_a_withheld_day_is_left_out_with_the_recipes_reason_not_the_pantrys() -> None:
    withheld = {
        "withheld": True,
        "ingredients_total": 5,
        "ingredients_covered": 1,
        "unmeasured_no_weight": ["eggs", "tomatoes", "onion"],
        "unmeasured_no_data": [],
    }
    week = summarize_week([_day(0, _n(500)), _day(1, withheld)])
    note = week["coverage_note"]
    assert week["confidence"] == "partial" and week["total_calories"] == 500
    assert "across the 1 of 2 eating days we could measure" in note
    assert "the recipe gives eggs, tomatoes and onion as counts or measures rather than weights" in note
    assert "pantry" not in note.lower()
