"""Per-recipe feedback: ratings attach to the exact recipe, through the same shrinkage as cuisine scores."""

from __future__ import annotations

from datetime import date

from mealsight.db.connection import Database
from mealsight.user_intelligence.meal_history import log_meal, rate_meal
from mealsight.user_intelligence.profile import get_user_profile


async def _cook(user_db: Database, recipe_db: Database, recipe_id: str | None, name: str, rating: int) -> int:
    meal = await log_meal(
        recipe_id, name, "tunisian", None, date.today(), user_db=user_db, recipe_db=recipe_db
    )
    await rate_meal(meal.id, rating, user_db=user_db, recipe_db=recipe_db)
    return meal.id


async def test_a_single_one_star_is_weak_evidence_not_a_verdict(
    user_db: Database, recipe_db: Database
) -> None:
    await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    profile = await get_user_profile(user_db)
    # (0.0 * 1 + 3 * 0.5) / (1 + 3): one rating counts a quarter as much as the neutral prior.
    assert profile.recipe_ratings == {"52870": 0.375}
    assert profile.recipe_rating_data_points == {"52870": 1}


async def test_more_ratings_of_the_same_recipe_pull_the_score_further(
    user_db: Database, recipe_db: Database
) -> None:
    for _ in range(3):
        await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    profile = await get_user_profile(user_db)
    assert profile.recipe_ratings["52870"] == 0.25  # (0 + 1.5) / 6
    assert profile.recipe_rating_data_points["52870"] == 3


async def test_ratings_attach_to_the_recipe_and_not_to_its_cuisine_or_neighbours(
    user_db: Database, recipe_db: Database
) -> None:
    await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    await _cook(user_db, recipe_db, "99999", "Shakshuka", 5)
    profile = await get_user_profile(user_db)
    assert profile.recipe_ratings["52870"] < 0.5 < profile.recipe_ratings["99999"]


async def test_clearing_a_rating_removes_the_recipe_score(user_db: Database, recipe_db: Database) -> None:
    meal_id = await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    await rate_meal(meal_id, None, user_db=user_db, recipe_db=recipe_db)
    assert (await get_user_profile(user_db)).recipe_ratings == {}


async def test_re_rating_is_the_correction_path_and_there_is_no_decay(
    user_db: Database, recipe_db: Database
) -> None:
    meal_id = await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    await rate_meal(meal_id, 5, user_db=user_db, recipe_db=recipe_db)
    assert (await get_user_profile(user_db)).recipe_ratings == {"52870": 0.625}
    # Nothing in the table is dated: a stored score never expires on its own.
    columns = {r["name"] for r in await user_db.fetch_all("PRAGMA table_info(preference_scores)")}
    assert "expires" not in columns


async def test_a_meal_with_no_recipe_id_adds_no_recipe_score(user_db: Database, recipe_db: Database) -> None:
    await _cook(user_db, recipe_db, None, "Leftovers", 1)
    assert (await get_user_profile(user_db)).recipe_ratings == {}


async def test_the_reference_corpus_columns_are_never_written(user_db: Database, recipe_db: Database) -> None:
    await recipe_db.execute(
        "INSERT INTO recipes (id, name, cuisine, ingredients, steps) "
        "VALUES ('52870', 'Chakchouka', 'Tunisian', '[]', '[]')"
    )
    await _cook(user_db, recipe_db, "52870", "Chakchouka", 1)
    row = await recipe_db.fetch_one(
        "SELECT average_rating, times_recommended FROM recipes WHERE id = '52870'"
    )
    assert row is not None
    assert row["average_rating"] is None
    assert not row["times_recommended"]


def test_nothing_in_the_application_writes_to_the_recipes_table() -> None:
    """recipes.db is the reference corpus: only the seeders may write it. A write anywhere else would put
    user data into a shared, hashed, snapshot-rebuilt database."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "mealsight"
    writes = re.compile(
        r"\b(UPDATE\s+recipes|INSERT\s+(OR\s+\w+\s+)?INTO\s+recipes|DELETE\s+FROM\s+recipes)\b", re.I
    )
    offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if "seed" not in path.parts and writes.search(path.read_text())
    ]
    assert offenders == []
