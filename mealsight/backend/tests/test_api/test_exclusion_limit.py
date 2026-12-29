"""The most recipes a plan request may exclude stays big enough for the whole recipe corpus.

The Meal Plan page remembers every recipe it has re-rolled away from (up to ROLLED_PAST_LIMIT, in
frontend/src/lib/planState.ts) and sends them all as exclusions so a re-roll never returns one. The
request's limit (MAX_EXCLUDED_RECIPES) was sized against a corpus of 250 recipes: a bare number like
that goes stale silently, so this fails the day the corpus outgrows it, or the page's cap and the
server's limit stop agreeing. Same pattern as the single-table scan for unit words and the staleness
check on the generated unit file."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from mealsight.api.routers.meal_plan import MAX_EXCLUDED_RECIPES, MAX_PLAN_DAYS, MealPlanRequest
from mealsight.db import get_recipe_db
from tests.corpus import requires_seeded_corpus

PLAN_STATE = Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "planState.ts"


def _page_cap() -> int:
    found = re.search(r"export const ROLLED_PAST_LIMIT = (\d+)", PLAN_STATE.read_text())
    assert found, "ROLLED_PAST_LIMIT is no longer exported from frontend/src/lib/planState.ts"
    return int(found.group(1))


def test_the_pages_cap_plus_the_days_being_replaced_fits_the_servers_limit() -> None:
    assert _page_cap() + MAX_PLAN_DAYS <= MAX_EXCLUDED_RECIPES, (
        f"the page may send {_page_cap()} remembered recipes and {MAX_PLAN_DAYS} being replaced, but the "
        f"request only takes {MAX_EXCLUDED_RECIPES}: a long run of re-rolls would be refused with a 422"
    )


@requires_seeded_corpus
async def test_the_corpus_has_not_outgrown_what_the_page_can_remember() -> None:
    rows = await get_recipe_db().fetch_all("SELECT COUNT(*) AS n FROM recipes")
    corpus = int(rows[0]["n"])
    assert corpus <= _page_cap(), (
        f"the corpus has {corpus} recipes but the page remembers at most {_page_cap()}: past that, "
        "the oldest "
        "re-rolled recipes are forgotten and the re-roll cycles again. Raise ROLLED_PAST_LIMIT in "
        "frontend/src/lib/planState.ts and MAX_EXCLUDED_RECIPES in the meal plan router together."
    )


def test_the_request_takes_exactly_its_limit_and_refuses_one_more() -> None:
    ids = [f"r{i}" for i in range(MAX_EXCLUDED_RECIPES)]
    assert MealPlanRequest(exclude_recipe_ids=ids).exclude_recipe_ids == ids
    with pytest.raises(ValidationError):
        MealPlanRequest(exclude_recipe_ids=[*ids, "one-more"])
