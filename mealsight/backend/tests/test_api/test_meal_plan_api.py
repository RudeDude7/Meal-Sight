"""POST /api/meal-plan as a plan the user works with: start date, locks, off days, validation."""

from __future__ import annotations

from datetime import timedelta

from mealsight.pantry.expiry import resolve_timezone, today_in
from tests.test_api.test_app import _meal_plan_manager, running_client

POOL = [(f"r{i}", f"cuisine{i}") for i in range(8)]


async def _post(body: dict[str, object]) -> tuple[int, dict[str, object]]:
    async with running_client(_meal_plan_manager(POOL)) as (client, _m):
        response = await client.post("/api/meal-plan", json=body)
    return response.status_code, response.json()


async def test_a_plan_carries_dates_from_the_requested_start() -> None:
    today = today_in(resolve_timezone("America/New_York"))
    start = today + timedelta(days=2)

    status, body = await _post({"days": 3, "start_date": start.isoformat(), "timezone": "America/New_York"})

    assert status == 200
    assert [d["date"] for d in body["days"]] == [(start + timedelta(days=i)).isoformat() for i in range(3)]  # type: ignore[union-attr]


async def test_the_start_date_defaults_to_today_in_the_viewers_zone() -> None:
    status, body = await _post({"days": 2, "timezone": "Pacific/Kiritimati"})

    assert status == 200
    assert body["start_date"] == today_in(resolve_timezone("Pacific/Kiritimati")).isoformat()


async def test_a_start_date_far_outside_the_window_is_refused() -> None:
    today = today_in(resolve_timezone(None))

    status, body = await _post({"days": 2, "start_date": (today + timedelta(days=400)).isoformat()})

    assert status == 400
    assert body["code"] == "invalid_start_date"


async def test_an_unknown_dietary_restriction_is_refused_not_silently_dropped() -> None:
    status, body = await _post({"days": 2, "dietary_restrictions": ["vegetarian", "moon-diet"]})

    assert status == 400
    assert body["code"] == "unknown_restriction"


async def test_spellings_of_a_restriction_are_normalised() -> None:
    status, _ = await _post({"days": 2, "dietary_restrictions": ["Gluten_Free", "vegetarian"]})

    assert status == 200


async def test_day_specs_must_match_the_number_of_days() -> None:
    status, body = await _post({"days": 3, "day_specs": [{"state": "open"}]})

    assert status == 400
    assert body["code"] == "validation_error"


async def test_a_locked_day_without_a_recipe_is_a_400() -> None:
    status, _ = await _post({"days": 2, "day_specs": [{"state": "locked"}, {"state": "open"}]})

    assert status == 400


async def test_locks_and_off_days_round_trip() -> None:
    status, body = await _post(
        {
            "days": 3,
            "day_specs": [{"state": "locked", "recipe_id": "r5"}, {"state": "off"}, {"state": "open"}],
        }
    )

    assert status == 200
    days = body["days"]
    assert [d["state"] for d in days] == ["planned", "off", "planned"]  # type: ignore[union-attr]
    assert days[0]["recipe_id"] == "r5" and days[0]["locked"] is True  # type: ignore[index]


async def test_a_swap_with_no_alternative_is_a_422_that_names_the_day() -> None:
    status, body = await _post(
        {
            "days": 2,
            "day_specs": [{"state": "locked", "recipe_id": "r0"}, {"state": "open"}],
            "exclude_recipe_ids": [f"r{i}" for i in range(1, 8)],
            "allow_partial": False,
        }
    )

    assert status == 422
    assert body["code"] == "plan_unsatisfiable"
    assert body["day_index"] == 1


async def test_the_same_swap_without_the_flag_is_a_partial_plan_with_the_day_unfilled() -> None:
    status, body = await _post(
        {
            "days": 2,
            "day_specs": [{"state": "locked", "recipe_id": "r0"}, {"state": "open"}],
            "exclude_recipe_ids": [f"r{i}" for i in range(1, 8)],
        }
    )

    assert status == 200
    assert body["plan_status"] == "partial"  # type: ignore[index]
    assert body["days"][1]["state"] == "unfilled"  # type: ignore[index]


async def test_more_days_than_the_cap_is_refused() -> None:
    status, _ = await _post({"days": 40})

    assert status == 422  # request validation


async def test_a_cooked_day_is_accepted_and_reported_done() -> None:
    status, body = await _post(
        {
            "days": 2,
            "day_specs": [{"state": "done", "recipe_id": "r5"}, {"state": "open"}],
        }
    )

    assert status == 200
    assert [d["state"] for d in body["days"]] == ["done", "planned"]  # type: ignore[union-attr]


async def test_a_cooked_day_without_a_recipe_is_a_400() -> None:
    status, _ = await _post({"days": 2, "day_specs": [{"state": "done"}, {"state": "open"}]})

    assert status == 400


async def test_a_leftover_day_two_days_after_its_cook_is_accepted_and_each_cook_offers_its_days() -> None:
    status, body = await _post(
        {
            "days": 4,
            "day_specs": [
                {"state": "locked", "recipe_id": "r0"},
                {"state": "locked", "recipe_id": "r1"},
                {"state": "leftover", "source_index": 0},
                {"state": "open"},
            ],
        }
    )

    assert status == 200
    days = body["days"]  # type: ignore[index]
    assert [d["state"] for d in days] == ["planned", "planned", "leftover", "planned"]
    assert days[2]["source_index"] == 0 and days[0]["servings"] == 4
    assert [o["day_index"] for o in days[1]["leftover_options"]] == [3]


async def test_a_leftover_on_a_pinned_day_is_a_400_and_the_list_leaves_locks_to_the_page() -> None:
    specs = [{"state": "locked", "recipe_id": f"r{i}"} for i in range(3)]

    status, body = await _post({"days": 3, "day_specs": specs, "pinned_days": [2]})
    assert status == 200
    assert [o["day_index"] for o in body["days"][0]["leftover_options"]] == [1, 2]  # type: ignore[index]

    refused, _ = await _post(
        {
            "days": 3,
            "day_specs": [specs[0], specs[1], {"state": "leftover", "source_index": 0}],
            "pinned_days": [2],
        }
    )
    assert refused == 400


async def test_a_leftover_more_than_three_days_out_is_a_400() -> None:
    specs: list[dict[str, object]] = [{"state": "locked", "recipe_id": "r0"}]
    specs += [{"state": "open"}] * 3 + [{"state": "leftover", "source_index": 0}]

    status, _ = await _post({"days": 5, "day_specs": specs})

    assert status == 400
