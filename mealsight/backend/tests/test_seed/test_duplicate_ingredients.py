"""merge_duplicate_ingredients: lines naming one ingredient become one line, so a pantry item cannot satisfy
a recipe twice and inflate its match score. Also guards the committed recipe snapshot against regressing."""

from __future__ import annotations

import json
from collections import Counter

from mealsight.matching.normalize import normalize_ingredient
from mealsight.seed.recipe_parsing import merge_duplicate_ingredients
from mealsight.seed.snapshot import digest_rows, snapshot_path


def _line(
    name: str, quantity: float | None, unit: str | None, raw: str, importance: str = "important"
) -> dict:
    return {"name": name, "quantity": quantity, "unit": unit, "importance": importance, "raw_measure": raw}


def test_no_duplicates_returns_the_same_list() -> None:
    lines = [_line("Onion", 1, None, "1"), _line("Garlic", 2, "clove", "2 cloves")]
    assert merge_duplicate_ingredients(lines) is lines


def test_same_unit_quantities_are_added() -> None:
    merged = merge_duplicate_ingredients([_line("Butter", 75, "g", "75g"), _line("butter", 200, "g", "200g")])
    assert len(merged) == 1
    assert (merged[0]["quantity"], merged[0]["unit"]) == (275, "g")
    assert merged[0]["raw_measure"] == "75g + 200g"
    assert "notes" not in merged[0]


def test_an_unquantified_second_use_becomes_a_note_not_a_second_line() -> None:
    merged = merge_duplicate_ingredients(
        [_line("Olive Oil", 4, "tbsp", "4 tbsp"), _line("Olive Oil", None, None, "drizzle")]
    )
    assert len(merged) == 1
    assert (merged[0]["quantity"], merged[0]["unit"]) == (4, "tbsp")
    assert merged[0]["notes"] == ["plus drizzle"]


def test_a_quantified_use_after_an_unquantified_one_takes_over_the_line() -> None:
    merged = merge_duplicate_ingredients(
        [_line("Parsley", None, None, "Handful"), _line("Parsley", 2, "tbsp", "2 tbsp")]
    )
    assert (merged[0]["quantity"], merged[0]["unit"]) == (2, "tbsp")
    assert merged[0]["notes"] == ["plus Handful"]


def test_different_units_are_never_added() -> None:
    merged = merge_duplicate_ingredients(
        [_line("Water", 1, "cup", "1 cup"), _line("Water", 1, "tbsp", "1 tbsp")]
    )
    assert merged[0]["quantity"] == 1 and merged[0]["unit"] == "cup"
    assert merged[0]["notes"] == ["plus 1 tbsp"]


def test_unparsed_units_are_not_mistaken_for_counts() -> None:
    # "5 tbs" and "6 tblsp" both parse with no unit; adding them as counts would produce 11 of nothing.
    merged = merge_duplicate_ingredients(
        [_line("Butter", 5, None, "5 tbs"), _line("Butter", 6, None, "6 tblsp")]
    )
    assert merged[0]["quantity"] == 5
    assert merged[0]["notes"] == ["plus 6 tblsp"]


def test_counts_are_added() -> None:
    merged = merge_duplicate_ingredients(
        [_line("Eggs", 3, None, "3 Medium"), _line("Eggs", 3, None, "3 Medium")]
    )
    assert merged[0]["quantity"] == 6


def test_the_highest_importance_wins_and_order_is_kept() -> None:
    merged = merge_duplicate_ingredients(
        [
            _line("Salt", 1, "tsp", "1 tsp", "optional"),
            _line("Flour", 1, "cup", "1 cup"),
            _line("Salt", 1, "tsp", "1 tsp", "critical"),
        ]
    )
    assert [m["name"] for m in merged] == ["Salt", "Flour"]
    assert merged[0]["importance"] == "critical"


def test_names_that_normalize_alike_are_merged() -> None:
    merged = merge_duplicate_ingredients([_line("Egg", 1, None, "1"), _line("Eggs", 2, None, "2")])
    assert len(merged) == 1 and merged[0]["quantity"] == 3


def test_the_committed_snapshot_has_no_duplicate_ingredient_lines_and_a_valid_digest() -> None:
    payload = json.loads(snapshot_path().read_text())
    rows = payload["recipes"]
    assert digest_rows(rows) == payload["_meta"]["sha256"]
    dupes = {}
    for row in rows:
        counts = Counter(normalize_ingredient(i["name"]) for i in json.loads(row["ingredients"]))
        repeated = [name for name, n in counts.items() if n > 1]
        if repeated:
            dupes[row["name"]] = repeated
    assert dupes == {}


async def test_reloading_nutrition_drops_a_key_the_current_normalizer_no_longer_writes(
    recipe_db,  # type: ignore[no-untyped-def]
) -> None:
    from mealsight.seed.load_nutrition import load_nutrition

    await recipe_db.execute(
        "INSERT INTO nutrition_reference (ingredient, calories_per_100g, protein_per_100g, carbs_per_100g, "
        "fat_per_100g, fiber_per_100g, sodium_per_100g, source) "
        "VALUES ('extra virgin olive oil', 1, 1, 1, 1, 1, 1, 'x')"
    )
    await load_nutrition(recipe_db)
    gone = await recipe_db.fetch_one(
        "SELECT 1 FROM nutrition_reference WHERE ingredient = 'extra virgin olive oil'"
    )
    kept = await recipe_db.fetch_one("SELECT 1 FROM nutrition_reference WHERE ingredient = 'olive oil'")
    assert gone is None and kept is not None
