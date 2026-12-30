"""The container rule and the grocery status words, enforced by the database itself.

mealsight/pantry/amounts.py is the one definition and every write path goes through it. These tests are about
the other half: a writer that does NOT (a script, a hand-run statement, a future bug) is refused by the
triggers in db/schema/pantry.sql, and the refusal is seen to happen, each rule on its own."""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.db.init import init_database

_BASE: dict[str, Any] = {
    "name": "olive oil",
    "quantity": 2.0,
    "unit": "bottle",
    "category": "other",
    "package_amount": 750.0,
    "package_unit": "ml",
    "remaining_amount": 1000.0,
    "sizes_differ": None,
}


async def _insert(db: Database, **fields: Any) -> None:
    row = {**_BASE, **fields}
    marks = ", ".join("?" for _ in row)
    await db.execute(f"INSERT INTO pantry ({', '.join(row)}) VALUES ({marks})", tuple(row.values()))  # noqa: S608


async def _ready(db: Database) -> Database:
    await init_database(db, db.schema_path)
    return db


# (what is wrong, the columns that make it so, a word of the refusal)
VIOLATIONS: list[tuple[str, dict[str, Any], str]] = [
    ("size without a unit", {"package_unit": None}, "all set or all empty"),
    ("size without an amount left", {"remaining_amount": None}, "all set or all empty"),
    ("a unit alone", {"package_amount": None, "remaining_amount": None}, "all set or all empty"),
    ("a unit that is not g or ml", {"package_unit": "oz"}, "g or ml"),
    ("a size of 0", {"package_amount": 0.0, "quantity": 1.0}, "above 0"),
    ("a negative size", {"package_amount": -5.0}, "above 0"),
    ("nothing left in a tracked row", {"remaining_amount": 0.0, "quantity": 1.0}, "above 0"),
    ("a size that is text", {"package_amount": "big"}, "above 0"),
    ("sizes_differ of 2", {"sizes_differ": 2}, "0, 1 or empty"),
    (
        "a quantity of 0",
        {"quantity": 0.0, "package_amount": None, "package_unit": None, "remaining_amount": None},
        "quantity is a number above 0",
    ),
    (
        "a negative quantity",
        {"quantity": -1.0, "package_amount": None, "package_unit": None, "remaining_amount": None},
        "quantity is a number above 0",
    ),
    (
        "a quantity that is text",
        {"quantity": "two", "package_amount": None, "package_unit": None, "remaining_amount": None},
        "quantity is a number above 0",
    ),
    ("a count that is not ceil(remaining / size)", {"quantity": 3.0}, "ceil"),
    ("a count too low for what is left", {"quantity": 1.0}, "ceil"),
    ("a fractional count on a tracked row", {"quantity": 1.5}, "ceil"),
    ("no count on a tracked row", {"quantity": None}, "ceil"),
]


@pytest.mark.parametrize(("what", "fields", "word"), VIOLATIONS, ids=[v[0] for v in VIOLATIONS])
async def test_an_insert_that_breaks_the_rule_is_refused_and_nothing_is_written(
    pantry_db: Database, what: str, fields: dict[str, Any], word: str
) -> None:
    await _ready(pantry_db)

    with pytest.raises(sqlite3.IntegrityError, match=f"pantry rule.*{word}"):
        await _insert(pantry_db, **fields)

    assert await pantry_db.fetch_all("SELECT * FROM pantry") == []


@pytest.mark.parametrize(("what", "fields", "word"), VIOLATIONS, ids=[v[0] for v in VIOLATIONS])
async def test_an_update_that_breaks_the_rule_is_refused_and_the_row_stays_as_it_was(
    pantry_db: Database, what: str, fields: dict[str, Any], word: str
) -> None:
    await _ready(pantry_db)
    await _insert(pantry_db, quantity=2.0, remaining_amount=1000.0)
    before = [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry")]

    sets = ", ".join(f"{k} = ?" for k in fields)
    with pytest.raises(sqlite3.IntegrityError, match=f"pantry rule.*{word}"):
        await pantry_db.execute(f"UPDATE pantry SET {sets}", tuple(fields.values()))  # noqa: S608

    assert [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry")] == before


@pytest.mark.parametrize(
    "fields",
    [
        {},  # a tracked row: 1000 ml in 750 ml bottles is 2
        {"quantity": 1.0, "remaining_amount": 750.0},  # exactly one full bottle
        {"quantity": 2.0, "remaining_amount": 750.01},  # a drop over one bottle is two
        {"quantity": 1.0, "remaining_amount": 0.01},  # the least that can be left
        {"sizes_differ": 1},
        {"sizes_differ": 0},
        {
            "quantity": 0.5,
            "package_amount": None,
            "package_unit": None,
            "remaining_amount": None,
        },  # untracked
        {"quantity": None, "package_amount": None, "package_unit": None, "remaining_amount": None},  # unknown
    ],
)
async def test_rows_that_keep_the_rule_are_accepted(pantry_db: Database, fields: dict[str, Any]) -> None:
    await _ready(pantry_db)

    await _insert(pantry_db, **fields)

    assert len(await pantry_db.fetch_all("SELECT * FROM pantry")) == 1


async def test_the_pantry_name_is_unique(pantry_db: Database) -> None:
    await _ready(pantry_db)
    await _insert(pantry_db)

    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        await _insert(pantry_db)
    await _insert(pantry_db, name="honey")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        await pantry_db.execute("UPDATE pantry SET name = 'olive oil' WHERE name = 'honey'")


async def test_remaining_may_not_exceed_what_the_containers_hold_even_without_the_count_check(
    pantry_db: Database,
) -> None:
    """remaining <= quantity x size follows from the count rule, so it never fires first. Its own clause is
    shown working by building the trigger again without the count rule's statement."""
    await _ready(pantry_db)
    row = await pantry_db.fetch_one("SELECT sql FROM sqlite_master WHERE name = 'pantry_rule_on_insert'")
    assert row is not None
    statements = str(row["sql"]).split("SELECT RAISE")
    kept = [st for st in statements if "ceil(" not in st]
    assert len(kept) == len(statements) - 1  # the count rule's statement was found and left out
    await pantry_db.execute("DROP TRIGGER pantry_rule_on_insert")
    await pantry_db.execute("DROP TRIGGER pantry_rule_on_update")
    await pantry_db.executescript(
        "SELECT RAISE".join(kept).replace("pantry_rule_on_insert", "only_hold_rule")
    )

    with pytest.raises(sqlite3.IntegrityError, match="at most quantity x package_amount"):
        await _insert(pantry_db, quantity=1.0, remaining_amount=900.0)
    await _insert(pantry_db, quantity=2.0, remaining_amount=900.0)


@pytest.mark.parametrize("status", ["active", "replaced", "recommendation"])
async def test_a_grocery_list_may_have_each_of_its_three_statuses(pantry_db: Database, status: str) -> None:
    await _ready(pantry_db)

    await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))


@pytest.mark.parametrize("status", ["done", "Active", "", "archived", None])
async def test_any_other_grocery_status_is_refused_on_insert_and_on_update(
    pantry_db: Database, status: str | None
) -> None:
    await _ready(pantry_db)
    with pytest.raises(sqlite3.IntegrityError, match="grocery rule"):
        await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES (?, '[]')", (status,))
    list_id = await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES ('replaced', '[]')")

    with pytest.raises(sqlite3.IntegrityError, match="grocery rule"):
        await pantry_db.execute("UPDATE grocery_lists SET status = ? WHERE id = ?", (status, list_id))

    row = await pantry_db.fetch_one("SELECT status FROM grocery_lists WHERE id = ?", (list_id,))
    assert row is not None and row["status"] == "replaced"


async def test_applying_the_schema_again_changes_nothing(pantry_db: Database) -> None:
    await _ready(pantry_db)
    await _insert(pantry_db)
    names = "SELECT type, name, sql FROM sqlite_master WHERE type IN ('trigger', 'index') ORDER BY name"
    before = [dict(r) for r in await pantry_db.fetch_all(names)]
    rows = [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry")]

    await init_database(pantry_db, pantry_db.schema_path)
    await init_database(pantry_db, pantry_db.schema_path)

    assert [dict(r) for r in await pantry_db.fetch_all(names)] == before
    assert [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry")] == rows
    kinds = {r["name"] for r in before}
    assert {
        "pantry_name_unique",
        "pantry_rule_on_insert",
        "pantry_rule_on_update",
        "grocery_status_on_insert",
        "grocery_status_on_update",
    } <= kinds


async def test_a_database_made_before_the_rules_keeps_every_row_and_gains_them(pantry_db: Database) -> None:
    schema = pantry_db.schema_path.read_text()
    old = schema[: schema.index("-- THE CONTAINER RULE")]
    await pantry_db.executescript(old)
    assert await pantry_db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'trigger'") == []
    await _insert(pantry_db)
    await _insert(
        pantry_db, name="rice", quantity=None, package_amount=None, package_unit=None, remaining_amount=None
    )
    await pantry_db.execute("INSERT INTO grocery_lists (status, items) VALUES ('recommendation', '[]')")
    before = [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry ORDER BY id")]

    await init_database(pantry_db, pantry_db.schema_path)

    assert [dict(r) for r in await pantry_db.fetch_all("SELECT * FROM pantry ORDER BY id")] == before
    with pytest.raises(sqlite3.IntegrityError, match="pantry rule"):
        await _insert(
            pantry_db,
            name="honey",
            quantity=0.0,
            package_amount=None,
            package_unit=None,
            remaining_amount=None,
        )


async def test_a_name_held_twice_is_reported_not_merged_and_the_database_still_starts(
    pantry_db: Database,
) -> None:
    schema = pantry_db.schema_path.read_text()
    await pantry_db.executescript(schema[: schema.index("-- THE CONTAINER RULE")])
    await _insert(pantry_db, quantity=2.0, remaining_amount=1000.0)
    await _insert(pantry_db, quantity=1.0, remaining_amount=600.0)

    await init_database(pantry_db, pantry_db.schema_path)

    assert len(await pantry_db.fetch_all("SELECT * FROM pantry")) == 2
    assert await pantry_db.fetch_all("SELECT 1 FROM sqlite_master WHERE name = 'pantry_name_unique'") == []
    assert len(await pantry_db.fetch_all("SELECT 1 FROM sqlite_master WHERE type = 'trigger'")) == 4
