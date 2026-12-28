"""A recipe line whose raw measure names a unit must be stored with that unit.

Found 2026-12-27: 268 lines in 134 recipes ("3 tbs", "2 tblsp", "1 tbls") were stored with no unit because
the parser did not know those spellings, so they read as bare counts everywhere a unit is read: "2 tbs" of
olive oil was 2 whole units (200 g in the nutrition sum, so Chakchouka came out at 653 kcal per serving
instead of 278), the recipe page showed "2 Olive Oil", and cooking deducted "2" from the pantry. These tests
hold the stored data to the parser, so a spelling the parser learns later, without the corpus being
re-parsed, fails here: `python -m mealsight.seed.snapshot reparse`, then `reparse-db`.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from mealsight.db import get_recipe_db
from mealsight.seed.recipe_parsing import parse_measure
from mealsight.seed.snapshot import _reparse_rows, snapshot_path
from tests.corpus import requires_seeded_corpus


def _unitless_lines_that_name_a_unit(rows: list[dict[str, Any]]) -> list[str]:
    return [
        f"{row['name'].strip()}: {line['raw_measure']!r} {line['name']}"
        for row in rows
        for line in json.loads(row["ingredients"])
        if line.get("unit") is None and parse_measure(line.get("raw_measure"))[1] is not None
    ]


def test_committed_snapshot_stores_every_unit_its_raw_measure_names() -> None:
    rows = json.loads(snapshot_path().read_text())["recipes"]
    assert _unitless_lines_that_name_a_unit(rows) == [], "re-parse: python -m mealsight.seed.snapshot reparse"


@requires_seeded_corpus
async def test_live_corpus_stores_every_unit_its_raw_measure_names() -> None:
    db = get_recipe_db()
    try:
        rows = [dict(r) for r in await db.fetch_all("SELECT name, ingredients FROM recipes")]
    finally:
        await db.close()
    assert _unitless_lines_that_name_a_unit(rows) == [], (
        "re-parse: python -m mealsight.seed.snapshot reparse-db"
    )


def _row(*lines: dict[str, Any]) -> dict[str, Any]:
    return {"id": "1", "name": "Test dish ", "ingredients": json.dumps(list(lines))}


def test_reparse_fills_a_missing_unit_and_leaves_the_quantity_alone() -> None:
    row = _row(
        {"name": "Olive Oil", "quantity": 2.0, "unit": None, "importance": "optional", "raw_measure": "2 tbs"}
    )
    changed = _reparse_rows([row])
    line = json.loads(row["ingredients"])[0]
    assert (line["quantity"], line["unit"]) == (2.0, "tbsp")
    assert changed == [
        {
            "id": "1",
            "name": "Test dish",
            "lines": [
                {"ingredient": "Olive Oil", "raw_measure": "2 tbs", "before": "2.0 None", "after": "2.0 tbsp"}
            ],
        }
    ]


def test_reparse_never_rewrites_a_merged_line_or_a_unit_that_is_already_set() -> None:
    merged = {
        "name": "Oil",
        "quantity": 3.0,
        "unit": "tbsp",
        "importance": "optional",
        "raw_measure": "2 tbsp + 1 tbsp",
    }
    summed_bare = {"name": "Egg", "quantity": 4.0, "unit": None, "importance": "core", "raw_measure": "1 + 3"}
    row = _row(merged, summed_bare)
    before = row["ingredients"]
    assert _reparse_rows([row]) == []
    assert row["ingredients"] == before


def test_reparse_leaves_a_descriptor_as_a_count() -> None:
    line = {"name": "Leek", "quantity": 1.0, "unit": None, "importance": "core", "raw_measure": "1 chopped"}
    row = _row(line)
    assert _reparse_rows([row]) == []


def test_reparse_reads_a_stated_weight_and_corrects_one_that_contradicts_the_raw_measure() -> None:
    bare = {
        "name": "Chicken Legs",
        "quantity": 2.0,
        "unit": None,
        "importance": "core",
        "raw_measure": "2 (460g)",
    }
    done = {**bare, "name": "Thighs", "stated_amount": 1.0, "stated_unit": "kg"}
    row = _row(bare, done)
    changed = _reparse_rows([row])
    first, second = json.loads(row["ingredients"])
    assert (first["stated_amount"], first["stated_unit"], first["quantity"]) == (460.0, "g", 2.0)
    assert (second["stated_amount"], second["stated_unit"]) == (460.0, "g")  # the raw measure says 460 g
    assert [entry["ingredient"] for entry in changed[0]["lines"]] == ["Chicken Legs", "Thighs"]


def _bare_lines_that_state_a_weight(rows: list[dict[str, Any]]) -> list[str]:
    from mealsight.seed.recipe_parsing import parse_stated_amount

    return [
        f"{row['name'].strip()}: {line['raw_measure']!r}"
        for row in rows
        for line in json.loads(row["ingredients"])
        if line.get("unit") is None
        and line.get("stated_amount") is None
        and parse_stated_amount(line.get("raw_measure"), line.get("quantity"), None) is not None
    ]


def test_committed_snapshot_stores_every_weight_its_measure_states() -> None:
    rows = json.loads(snapshot_path().read_text())["recipes"]
    assert _bare_lines_that_state_a_weight(rows) == [], "re-parse: python -m mealsight.seed.snapshot reparse"


def test_reparse_rewrites_a_quantity_the_old_parser_got_wrong() -> None:
    """ "1-1/2 cups" was stored as 1 cup, "1 pound (455 grams)" as 1 gram, "1 - 14-ounce can" as 1 ounce."""
    lines = [
        {"name": "Chips", "quantity": 1.0, "unit": "cup", "importance": "core", "raw_measure": "1-⅓ cups"},
        {
            "name": "Cheese",
            "quantity": 1.0,
            "unit": "g",
            "importance": "core",
            "raw_measure": "1 pound (455 grams)",
        },
        {
            "name": "Milk",
            "quantity": 1.0,
            "unit": "oz",
            "importance": "core",
            "raw_measure": "1 – 14-ounce can",
        },
    ]
    row = _row(*lines)
    changed = _reparse_rows([row])
    chips, cheese, milk = json.loads(row["ingredients"])
    assert (chips["quantity"], chips["unit"]) == (pytest.approx(4 / 3), "cup")
    assert (cheese["quantity"], cheese["unit"]) == (1.0, "lb")
    assert (milk["quantity"], milk["unit"], milk["stated_amount"], milk["stated_unit"]) == (
        1.0,
        "can",
        14.0,
        "oz",
    )
    assert len(changed[0]["lines"]) == 3
    assert _reparse_rows([row]) == []  # and a second pass changes nothing


def test_committed_snapshot_is_what_reparse_would_write() -> None:
    rows = json.loads(snapshot_path().read_text())["recipes"]
    assert _reparse_rows(rows) == [], "re-parse: python -m mealsight.seed.snapshot reparse"
