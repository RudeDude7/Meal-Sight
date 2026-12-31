"""A fresh data directory (no database files at all) starts: the tables exist before anything reads them.

Found by walking the README from nothing: the grocery migration ran before the pantry tables existed
("no such table"), and three MCP servers creating the same new files at once failed with
"database is locked"."""

from __future__ import annotations

from pathlib import Path

from mealsight.api import app as app_module
from mealsight.db import close_all, get_pantry_db, get_recipe_db


async def test_the_databases_exist_before_the_migration_and_the_servers_touch_them(
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    seen: dict[str, list[str]] = {}
    # The test isolation already created empty databases; a fresh directory has none, so remove them.
    await close_all()
    for db in (get_pantry_db(), get_recipe_db()):
        for suffix in ("", "-wal", "-shm"):
            Path(str(db.path) + suffix).unlink(missing_ok=True)

    async def fake_start(app, startup, make_manager) -> None:  # type: ignore[no-untyped-def]
        for name, db in (("pantry", get_pantry_db()), ("recipes", get_recipe_db())):
            rows = await db.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")
            seen[name] = sorted(str(r["name"]) for r in rows)

    monkeypatch.setattr(app_module, "start_mcp_in_background", fake_start)
    app = app_module.create_app()
    async with app.router.lifespan_context(app):
        for _ in range(100):
            if seen:
                break
            import asyncio

            await asyncio.sleep(0.05)

    assert "grocery_lists" in seen["pantry"] and "pantry" in seen["pantry"]
    assert "recipes" in seen["recipes"] and "ingredient_synonyms" in seen["recipes"]


async def test_a_failed_seed_still_closes_its_connections_so_the_process_can_exit(
    monkeypatch,  # type: ignore[no-untyped-def]
) -> None:
    """Without this a seed that raised printed its traceback and then hung the terminal (an open connection
    keeps the interpreter alive)."""
    import pytest

    from mealsight.seed import seed_all

    closed: list[bool] = []

    async def boom(from_snapshot: bool = False) -> int:
        raise RuntimeError("seed failed")

    async def record_close() -> None:
        closed.append(True)

    monkeypatch.setattr(seed_all, "_seed", boom)
    monkeypatch.setattr(seed_all, "close_all", record_close)
    with pytest.raises(RuntimeError):
        await seed_all._run(True)
    assert closed == [True]
