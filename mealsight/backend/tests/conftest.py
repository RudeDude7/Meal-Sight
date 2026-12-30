"""Suite-wide pytest hooks."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import quote

import pytest

from mealsight.config.settings import settings
from tests.corpus import SEED_REASON, recipes_seeded

REQUIRE_CORPUS_ENV = "MEALSIGHT_REQUIRE_CORPUS"

# The three databases the app really uses, as the settings said when the run began (before any test could
# repoint them). The isolation fixture below keeps every test away from them.
_LIVE_DATABASES: dict[str, tuple[str, Path]] = {
    "pantry_db_path": ("PANTRY_DB_PATH", Path(settings.pantry_db_path)),
    "recipes_db_path": ("RECIPES_DB_PATH", Path(settings.recipes_db_path)),
    "user_intelligence_db_path": ("USER_INTELLIGENCE_DB_PATH", Path(settings.user_intelligence_db_path)),
}


def pytest_sessionstart(session: pytest.Session) -> None:
    """Where the seeded corpus is required (CI), its absence is a failure, not a pile of quiet skips.

    Tests that need the real corpus skip when it is missing, which is right on a laptop with no database.
    In CI that would turn the coverage guards into no-ops that still report green, so CI sets
    MEALSIGHT_REQUIRE_CORPUS=1 and a missing or empty corpus stops the run here, naming what to do.
    """
    if os.environ.get(REQUIRE_CORPUS_ENV) and not recipes_seeded():
        pytest.exit(
            f"{REQUIRE_CORPUS_ENV} is set but the recipe corpus is not seeded ({SEED_REASON}). "
            "Seed it before running the suite; refusing to continue with the corpus tests silently skipped.",
            returncode=2,
        )


@pytest.fixture(autouse=True)
def _forget_rejected_credentials() -> None:
    """A 401 is remembered process-wide so the next call fails fast (providers.credentials). Tests must
    not inherit each other's rejections."""
    from mealsight.providers import credentials

    credentials.reset()


def _asks_for_the_real_corpus(node: pytest.Item) -> bool:
    """A test says so with `requires_seeded_corpus` (tests/corpus.py): the one explicit way to ask."""
    return any(
        mark.name == "skipif" and mark.kwargs.get("reason") == SEED_REASON for mark in node.iter_markers()
    )


@pytest.fixture(scope="session")
def _corpus_copy(tmp_path_factory: pytest.TempPathFactory) -> Path | None:
    """A private copy of the seeded recipe corpus for the tests that ask for it, or None when there is none.

    Made with SQLite's backup API, which reads what the database really holds: these files run in WAL mode, so
    copying the .db file alone would silently lose whatever is still in the -wal file. The original is opened
    read-only and never changed."""
    live = _LIVE_DATABASES["recipes_db_path"][1]
    if not live.exists():
        return None
    copy = tmp_path_factory.mktemp("corpus") / "recipes.db"
    source = sqlite3.connect(f"file:{quote(str(live))}?mode=ro", uri=True)
    target = sqlite3.connect(copy)
    try:
        source.backup(target)
    except sqlite3.Error:
        return None
    finally:
        target.close()
        source.close()
    return copy


@pytest.fixture(autouse=True)
async def _isolated_databases(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[None]:
    """No test can reach the app's real databases (data/pantry.db, recipes.db, user_intelligence.db).

    Every test gets its own databases, schema only, in a temp directory: the settings paths, the environment
    (so the MCP servers some tests start as subprocesses inherit them) and the process-wide connections all
    point there. A test that needs the seeded recipe corpus asks with `requires_seeded_corpus` and gets a
    private COPY of it, never the original. Fixtures further down (a test directory's own conftest) may
    repoint these again.
    """
    from mealsight.db import close_all, get_pantry_db, get_recipe_db, get_user_db
    from mealsight.db.init import init_database
    from mealsight.matching.synonyms import reset_synonym_cache
    from mealsight.pantry.shelf_life import reset_shelf_life_cache

    isolated = tmp_path / "isolated_data"
    isolated.mkdir()
    for field, (env_name, live) in _LIVE_DATABASES.items():
        target = isolated / live.name
        if field == "recipes_db_path" and _asks_for_the_real_corpus(request.node):
            corpus = request.getfixturevalue("_corpus_copy")
            if corpus is not None:
                target = corpus
        monkeypatch.setattr(settings, field, target)
        monkeypatch.setenv(env_name, str(target))
    monkeypatch.setattr(settings, "strict_invariants", True)  # a plan that breaks its rules is refused
    monkeypatch.setenv("STRICT_INVARIANTS", "1")
    await close_all()
    reset_synonym_cache()
    reset_shelf_life_cache()
    # A fresh database has its schema, as an app's startup leaves it (empty tables, no seeded rows): one with
    # no tables at all is not a state the app is ever in. A test that needs rows puts them there itself.
    for database in (get_pantry_db(), get_recipe_db(), get_user_db()):
        if not database.path.exists():  # a copy of the corpus already has its schema
            await init_database(database, database.schema_path)
    yield
    await close_all()
