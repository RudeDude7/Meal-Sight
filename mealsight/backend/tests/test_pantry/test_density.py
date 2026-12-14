"""The density table against the real recipe corpus."""

from __future__ import annotations

import json
from collections import Counter

from mealsight.db import get_recipe_db
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import load_synonym_map, resolve_canonical
from mealsight.pantry.amounts import unit_kind
from mealsight.pantry.density import DENSITY_G_PER_ML
from tests.corpus import requires_seeded_corpus


@requires_seeded_corpus
async def test_every_key_is_a_canonical_ingredient_name() -> None:
    synonyms = await load_synonym_map(get_recipe_db())
    not_canonical = {
        key: resolve_canonical(normalize_ingredient(key), synonyms)
        for key in DENSITY_G_PER_ML
        if resolve_canonical(normalize_ingredient(key), synonyms) != key
    }
    assert not_canonical == {}  # a key that is not canonical would never be looked up


def test_every_density_is_plausible_for_a_food() -> None:
    # Spices at ~0.4 g/ml up to honey and tomato paste at ~1.4: anything outside is a typo.
    for name, density in DENSITY_G_PER_ML.items():
        assert 0.3 < density < 1.6, name


@requires_seeded_corpus
async def test_the_table_converts_most_volumetric_corpus_lines() -> None:
    """Regression guard on coverage: 465 of 769 lines (60.5%) when the table was built."""
    db = get_recipe_db()
    synonyms = await load_synonym_map(db)
    counts: Counter[str] = Counter()
    for row in await db.fetch_all("SELECT ingredients FROM recipes"):
        for line in json.loads(row["ingredients"]):
            if line.get("quantity") is None or unit_kind(line.get("unit")) != "volume":
                continue
            canonical = resolve_canonical(normalize_ingredient(line["name"]), synonyms)
            counts["volumetric"] += 1
            counts["convertible"] += canonical in DENSITY_G_PER_ML
    assert counts["volumetric"] > 700
    assert counts["convertible"] / counts["volumetric"] > 0.55
