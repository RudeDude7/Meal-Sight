"""Tests that need the REAL seeded recipe corpus (not a hand-built one) say so with `requires_seeded_corpus`.

The databases are git-ignored, so a clean checkout has none. A test that reads the real corpus must
therefore either skip cleanly or build its own data; it must never run against whatever happens to be
there. This module is the one definition of "seeded", used by every such test, so the convention cannot
drift between files.

"Seeded" means the recipes table HAS ROWS, not merely that recipes.db exists. The suite itself creates
empty, schema-only database files (the app's startup initialises them), so a bare `exists()` is true on
the second run of a clean checkout and the test would then run against nothing and fail. That is exactly
how a volumetric-line count of 0 reached CI.

A skip says why, and `-rs` prints every reason. Where the corpus is supposed to be there (CI seeds it),
set MEALSIGHT_REQUIRE_CORPUS=1 and tests/conftest.py turns "not seeded" into a hard failure at the start
of the run, so a skipped coverage guard can never be mistaken for a passing one.
"""

from __future__ import annotations

import sqlite3
from urllib.parse import quote

import pytest

from mealsight.config.settings import settings

SEED_REASON = "recipes.db has not been seeded yet — run `mealsight-seed` first"


def recipes_seeded() -> bool:
    """True when the real recipes database exists AND holds recipes. Read-only; never creates anything."""
    path = settings.recipes_db_path
    if not path.exists():
        return False
    try:
        with sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True) as connection:
            row = connection.execute("SELECT COUNT(*) FROM recipes").fetchone()
    except sqlite3.Error:
        return False  # not a database, or no recipes table: unseeded
    return bool(row and row[0] > 0)


requires_seeded_corpus = pytest.mark.skipif(not recipes_seeded(), reason=SEED_REASON)
