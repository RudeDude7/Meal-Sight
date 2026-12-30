"""Schema initialization for MealSight's three databases.

init_database() / init_all_databases() are idempotent — every schema file
under mealsight/db/schema/ uses CREATE TABLE IF NOT EXISTS and CREATE
INDEX IF NOT EXISTS throughout, so applying a schema against an
already-initialized database is a no-op, not an error. This is exactly
what makes it safe to call on every single server startup (see each MCP
server's own __main__.py), not just once during a manual deploy step:
a restart re-applies the identical schema, creates nothing new, and
touches zero existing rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mealsight.db.connection import Database, get_pantry_db, get_recipe_db, get_user_db
from mealsight.utils.logging import get_logger

logger = get_logger("mealsight.db.init")


@dataclass(slots=True, frozen=True)
class SchemaInitResult:
    """Which tables init_database actually created this call versus
    which ones were already there — the two are meaningfully different
    events (a genuinely fresh database directory versus an ordinary
    restart against one that already exists), and a caller logging
    "database initialized" with no further detail can't tell them apart
    after the fact."""

    created_tables: list[str]
    existing_tables: list[str]


async def _table_names(db: Database) -> list[str]:
    rows = await db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    return [row["name"] for row in rows]


# Columns added to a table after databases already existed. CREATE TABLE IF NOT EXISTS leaves an
# existing table alone, so a database created before a column was added gets it here, with the same
# definition the schema file gives it. Idempotent: a column that is already there is skipped.
_ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "pantry": {
        "expiry_date": "TEXT",
        "expiry_source": "TEXT NOT NULL DEFAULT 'estimated'",
        "manufactured_date": "TEXT",
        "duration_value": "INTEGER",
        "duration_unit": "TEXT",
        "vision_text": "TEXT",
        "vision_confidence": "TEXT",
        "vision_uncertain": "INTEGER NOT NULL DEFAULT 0",
        "package_amount": "REAL",
        "package_unit": "TEXT",
        "remaining_amount": "REAL",
        "sizes_differ": "INTEGER",
        "display_name": "TEXT",
    },
    "consumption_log": {"unit": "TEXT"},
    "grocery_lists": {"plan": "TEXT"},
}


async def _add_missing_columns(db: Database) -> None:
    for table, columns in _ADDED_COLUMNS.items():
        existing = {row["name"] for row in await db.fetch_all(f"PRAGMA table_info({table})")}  # noqa: S608
        if not existing:
            continue  # this database has no such table (another database's schema)
        for name, definition in columns.items():
            if name not in existing:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")  # noqa: S608
                logger.info("column_added", db=db.name, table=table, column=name)


async def _retire_extra_active_lists(db: Database) -> int:
    """A grocery_lists table made before "at most one active list" was enforced may hold several (each
    recommendation used to leave its list active). Reads only ever used the newest, so the others become
    'replaced': what the app showed does not change, and the schema's unique index can then be created.
    Returns how many were retired."""
    if "grocery_lists" not in await _table_names(db):
        return 0
    row = await db.fetch_one("SELECT COUNT(*) AS n FROM grocery_lists WHERE status = 'active'")
    extra = int(row["n"]) - 1 if row else 0
    if extra <= 0:
        return 0
    await db.execute(
        "UPDATE grocery_lists SET status = 'replaced' WHERE status = 'active' "
        "AND id != (SELECT MAX(id) FROM grocery_lists WHERE status = 'active')"
    )
    logger.info("extra_active_grocery_lists_retired", db=db.name, count=extra)
    return extra


async def _enforce_unique_pantry_names(db: Database) -> bool:
    """One row per pantry name, enforced by a unique index (every lookup is by name, so two rows with one name
    make them ambiguous). The index cannot exist while a name is held twice, and choosing which row survives
    would be a guess about someone's data: so duplicates are reported loudly and the index is left out until
    they are resolved, never merged here. Idempotent. Returns whether the index is in place."""
    if "pantry" not in await _table_names(db):
        return False
    duplicates = await db.fetch_all(
        "SELECT name, COUNT(*) AS n FROM pantry GROUP BY name HAVING COUNT(*) > 1"
    )
    if duplicates:
        logger.error(
            "pantry_names_not_unique_index_skipped",
            db=db.name,
            names=[row["name"] for row in duplicates],
        )
        return False
    await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS pantry_name_unique ON pantry(name)")
    return True


async def init_database(db: Database, schema_path: Path) -> SchemaInitResult:
    before = set(await _table_names(db))

    await _retire_extra_active_lists(db)  # before the schema's unique index can be created
    sql = schema_path.read_text()
    await db.executescript(sql)
    await _add_missing_columns(db)
    await _enforce_unique_pantry_names(db)

    after = await _table_names(db)
    created = sorted(set(after) - before)
    existing = sorted(before)

    logger.info("database_initialized", db=db.name, created_tables=created, existing_tables=existing)
    return SchemaInitResult(created_tables=created, existing_tables=existing)


async def init_all_databases() -> dict[str, SchemaInitResult]:
    results: dict[str, SchemaInitResult] = {}
    for db in (get_pantry_db(), get_recipe_db(), get_user_db()):
        results[db.name] = await init_database(db, db.schema_path)
    return results


async def reset_database(db: Database, *, confirm: bool = False) -> None:
    """Drops every table in db and reapplies its schema from scratch.

    Meant for test fixtures and local development only — refuses to run
    unless confirm=True is passed explicitly, since this is a destructive,
    irreversible operation and a default-on footgun is exactly what
    confirm=False as the default is meant to prevent.
    """
    if not confirm:
        raise ValueError(
            f"reset_database({db.name!r}) refused: this drops every table and requires confirm=True"
        )

    tables = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )
    async with db.transaction() as connection:
        for row in tables:
            # Table names here come from sqlite_master itself, never from
            # caller- or user-supplied input, so interpolating the name is
            # safe — SQL has no bind-parameter placeholder for identifiers,
            # only for values, so this is the only way to express it at all.
            await connection.execute(f"DROP TABLE IF EXISTS {row['name']}")

    await init_database(db, db.schema_path)
