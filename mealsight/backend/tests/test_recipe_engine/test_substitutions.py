"""Tests for mealsight.recipe_engine.substitutions.find_substitutions."""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.recipe_engine.substitutions import find_substitutions
from tests.test_recipe_engine.conftest import insert_substitution


async def test_ranked_by_flavor_impact_minimal_first(recipe_db: Database) -> None:
    await insert_substitution(recipe_db, "butter", "margarine", flavor_impact="significant")
    await insert_substitution(recipe_db, "butter", "applesauce", flavor_impact="noticeable")
    await insert_substitution(recipe_db, "butter", "vegan margarine", flavor_impact="minimal")

    result = await find_substitutions(recipe_db, "butter", reason="unavailable")

    assert [s.substitute for s in result.suggestions] == [
        "vegan margarine",
        "applesauce",
        "margarine",
    ]


async def test_dietary_reason_with_dairy_free_constraint_excludes_dairy_substitutes(
    recipe_db: Database,
) -> None:
    await insert_substitution(recipe_db, "butter", "olive oil", flavor_impact="noticeable")
    await insert_substitution(recipe_db, "butter", "heavy cream", flavor_impact="minimal")

    result = await find_substitutions(
        recipe_db, "butter", reason="dietary", dietary_restrictions=["dairy_free"]
    )

    substitutes = [s.substitute for s in result.suggestions]
    assert "heavy cream" not in substitutes
    assert "olive oil" in substitutes
    assert result.excluded_count == 1


async def test_allergic_reason_with_nut_free_constraint_excludes_nut_substitutes(
    recipe_db: Database,
) -> None:
    await insert_substitution(recipe_db, "milk", "almond milk", flavor_impact="minimal")
    await insert_substitution(recipe_db, "milk", "oat milk", flavor_impact="noticeable")

    result = await find_substitutions(recipe_db, "milk", reason="allergic", dietary_restrictions=["nut_free"])

    substitutes = [s.substitute for s in result.suggestions]
    assert "almond milk" not in substitutes
    assert "oat milk" in substitutes


async def test_unavailable_reason_does_not_filter_by_dietary_restrictions(recipe_db: Database) -> None:
    await insert_substitution(recipe_db, "butter", "heavy cream", flavor_impact="minimal")

    result = await find_substitutions(
        recipe_db, "butter", reason="unavailable", dietary_restrictions=["dairy_free"]
    )

    assert [s.substitute for s in result.suggestions] == ["heavy cream"]
    assert result.excluded_count == 0


async def test_no_substitutions_found_returns_empty_list(recipe_db: Database) -> None:
    result = await find_substitutions(recipe_db, "unobtainium", reason="unavailable")

    assert result.suggestions == []
    assert result.excluded_count == 0


async def test_a_dairy_free_user_is_offered_plant_milks_for_milk(recipe_db: Database) -> None:
    """Found 2026-12-27: the lexicon read "almond milk" as dairy, so a dairy-free user lost every milk
    substitute, which is the opposite of helpful."""
    for substitute in ("almond milk", "oat milk", "soy milk", "heavy cream"):
        await insert_substitution(recipe_db, "milk", substitute)

    result = await find_substitutions(
        recipe_db, "milk", reason="dietary", dietary_restrictions=["dairy-free"]
    )

    assert sorted(s.substitute for s in result.suggestions) == ["almond milk", "oat milk", "soy milk"]
    assert result.excluded_count == 1


async def test_a_nut_free_user_is_never_offered_almond_milk_or_cashew_cream(recipe_db: Database) -> None:
    for original, substitute in (
        ("milk", "almond milk"),
        ("milk", "oat milk"),
        ("heavy cream", "cashew cream"),
    ):
        await insert_substitution(recipe_db, original, substitute)

    milk = await find_substitutions(recipe_db, "milk", reason="dietary", dietary_restrictions=["nut-free"])
    cream = await find_substitutions(
        recipe_db, "heavy cream", reason="dietary", dietary_restrictions=["nut-free"]
    )

    assert [s.substitute for s in milk.suggestions] == ["oat milk"]
    assert cream.suggestions == []


async def test_nothing_the_shipped_table_offers_breaks_the_restriction_it_was_asked_under(
    recipe_db: Database,
) -> None:
    """Every row of the real substitutions table, under each of the five tag-backed restrictions."""
    import json
    from importlib import resources

    from mealsight.matching.diet import derive_dietary_tags, tag_violations

    table = json.loads(resources.files("mealsight.seed").joinpath("data", "substitutions.json").read_text())
    rows = table if isinstance(table, list) else table["substitutions"]
    for row in rows:
        await insert_substitution(recipe_db, row["original_ingredient"], row["substitute"])

    for restriction in ("vegetarian", "vegan", "dairy-free", "gluten-free", "nut-free"):
        for original in {r["original_ingredient"] for r in rows}:
            result = await find_substitutions(
                recipe_db, original, reason="dietary", dietary_restrictions=[restriction]
            )
            for suggestion in result.suggestions:
                assert tag_violations(restriction, [suggestion.substitute]) == [], (
                    restriction,
                    original,
                    suggestion.substitute,
                )
    assert derive_dietary_tags(["almond milk"]) == ["vegetarian", "vegan", "dairy_free", "gluten_free"]
