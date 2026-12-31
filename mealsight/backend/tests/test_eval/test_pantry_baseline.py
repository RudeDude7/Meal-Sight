"""The demo pantry, rebuilt from the committed fixture, must hash to what the evaluation baseline
recorded.

The baseline stores a hash of the pantry its dimensions were measured on (names, quantities,
shelf-life days). The gate treats a mismatch as a mere note for the matcher-only run CI does, so a
drifted pantry could sit unremarked for weeks: that is exactly how one row ('or corn' to
'sweetcorn') went unnoticed from 2026-12-12. This test builds the pantry offline, the way the demo
and CI do, and fails the moment it differs from the recorded hash or from a recorded, documented
equivalent.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from eval.compare import BASELINE_PATH
from eval.runner import pantry_snapshot
from mealsight.config.settings import settings
from mealsight.db import close_all, get_recipe_db
from mealsight.db.connection import SCHEMA_DIR, Database
from mealsight.db.init import init_database
from mealsight.matching.synonyms import reset_synonym_cache
from mealsight.pantry.shelf_life import reset_shelf_life_cache
from mealsight.seed.demo_pantry import load_demo_pantry
from tests.corpus import requires_seeded_corpus


@pytest.fixture
async def built_pantry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Database]:
    reset_synonym_cache()
    reset_shelf_life_cache()
    db = Database(tmp_path / "pantry.db", name="pantry", schema_path=SCHEMA_DIR / "pantry.sql")
    await init_database(db, db.schema_path)
    monkeypatch.setattr("eval.runner.get_pantry_db", lambda: db)
    yield db
    await db.close()
    await (
        close_all()
    )  # load_demo_pantry opens the real databases' singletons: close them or the run never exits
    reset_synonym_cache()
    reset_shelf_life_cache()


@requires_seeded_corpus
async def test_the_demo_pantry_built_from_the_fixture_matches_the_baseline_or_a_recorded_equivalent(
    built_pantry: Database,
) -> None:
    await load_demo_pantry(
        pantry_db=built_pantry, recipe_db=get_recipe_db(), fixture_path=settings.demo_pantry_fixture_path
    )
    snapshot = await pantry_snapshot()

    provenance = json.loads(BASELINE_PATH.read_text())["provenance"]
    # Each accepted hash carries ITS OWN row count. The baseline's pantry had 90 rows; the equivalent recorded
    # for the dangling-preposition fix has 89, because "strawberry in" and "strawberry" were always one item
    # and the fixture recorded two only because the old normalizer left "in" behind. 89 is the true count.
    accepted = {provenance["pantry_content_sha256"]: provenance["pantry_rows"]} | {
        e["sha256"]: e["rows"] for e in provenance.get("pantry_content_equivalents", [])
    }
    assert snapshot["fixture_sha256"] == provenance["pantry_fixture_sha256"], (
        "the fixture file itself changed"
    )
    assert snapshot["pantry_content_sha256"] in accepted, (
        f"the demo pantry now hashes to {snapshot['pantry_content_sha256']}, which the baseline neither "
        f"recorded ({provenance['pantry_content_sha256']}) nor lists as an equivalent: find which row "
        "changed and why, then either fix it or record it (with evidence) under "
        "provenance.pantry_content_equivalents"
    )
    assert snapshot["rows_at_run_start"] == accepted[snapshot["pantry_content_sha256"]]
