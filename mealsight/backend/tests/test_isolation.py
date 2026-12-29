"""No test can reach the app's real databases: the guard in tests/conftest.py, and proof that it holds.

The real databases are data/pantry.db, recipes.db and user_intelligence.db. A test that does not ask for them
gets its own empty ones in a temp directory, through the settings, the environment and the process-wide
connections alike; a test that needs the seeded recipe corpus asks with `requires_seeded_corpus` and gets a
private copy, never the original. (That nothing in data/ moved is checked once per change by comparing the
files' mtimes across a full run, not here: a running app legitimately writes its own WAL file.)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from mealsight.config.settings import DEFAULT_DATA_DIR, settings
from mealsight.db import get_pantry_db, get_recipe_db, get_user_db
from tests.corpus import requires_seeded_corpus


def _inside(path: Path, directory: Path) -> bool:
    return directory.resolve() in path.resolve().parents


def test_the_settings_point_every_database_at_a_temp_directory(tmp_path: Path) -> None:
    for path in (settings.pantry_db_path, settings.recipes_db_path, settings.user_intelligence_db_path):
        assert _inside(Path(path), tmp_path), path
        assert not _inside(Path(path), DEFAULT_DATA_DIR), path


def test_the_environment_a_subprocess_inherits_points_there_too(tmp_path: Path) -> None:
    """The MCP servers some tests start are separate processes: they read the environment, not settings."""
    code = (
        "from mealsight.config.settings import settings; "
        "print(settings.pantry_db_path); print(settings.recipes_db_path); "
        "print(settings.user_intelligence_db_path)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=dict(os.environ)
    ).stdout.split()
    assert len(out) == 3 and all(_inside(Path(p), tmp_path) for p in out), out


async def test_a_write_to_the_default_pantry_path_lands_in_the_temp_directory_not_in_data(
    tmp_path: Path,
) -> None:
    """The probe that leaked was exactly this: code that never named a database used the default one."""
    db = get_pantry_db()
    await db.execute("CREATE TABLE planted (id INTEGER PRIMARY KEY, note TEXT)")
    await db.execute("INSERT INTO planted (note) VALUES ('this must never reach data/')")
    await db.close()

    assert _inside(Path(db.path), tmp_path) and Path(db.path).exists()
    assert not _inside(Path(db.path), DEFAULT_DATA_DIR)


async def test_the_other_two_databases_are_redirected_the_same_way(tmp_path: Path) -> None:
    for db in (get_recipe_db(), get_user_db()):
        assert _inside(Path(db.path), tmp_path), db.path
        await db.close()


@requires_seeded_corpus
async def test_a_test_that_asks_for_the_corpus_gets_a_copy_not_the_original(tmp_path: Path) -> None:
    path = Path(settings.recipes_db_path)
    assert not _inside(path, DEFAULT_DATA_DIR) and path.exists()
    db = get_recipe_db()
    row = await db.fetch_one("SELECT COUNT(*) AS n FROM recipes")
    assert row is not None and row["n"] > 0
    await db.execute("CREATE TABLE planted (id INTEGER)")  # writing to the copy never reaches the original
    await db.close()
