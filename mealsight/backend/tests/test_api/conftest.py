"""API tests that go through the cook endpoint do not read the real recipe database.

POST /api/cook loads the synonym table so a recipe's own spelling can be matched to the canonical name. The
tests here use a fake MCP manager and hand-built recipes, so they must not depend on whatever recipes.db is on
disk: seeded on a laptop, empty on a clean runner. Both are pinned to an empty synonym map.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _cook_reads_no_real_database(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_synonyms(_db: object) -> dict[str, str]:
        return {}

    monkeypatch.setattr("mealsight.api.routers.cook.load_synonym_map", no_synonyms)
    monkeypatch.setattr("mealsight.api.routers.cook.get_recipe_db", lambda: None)
