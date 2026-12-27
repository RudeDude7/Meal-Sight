"""No scaled recipe in the real corpus renders a required quantity as zero, at any serving count.

At 1 serving 49 ingredient lines across 31 recipes used to read "0 cup Olive Oil" or "0 tsp Salt"; the
quantity underneath was right (the cook deducted it), only the rendering rounded to nothing.
"""

from __future__ import annotations

from mealsight.db import get_recipe_db
from mealsight.recipe_engine.scaling import scale_recipe
from tests.corpus import requires_seeded_corpus

pytestmark = requires_seeded_corpus


async def test_no_ingredient_is_ever_rendered_as_zero() -> None:
    db = get_recipe_db()
    try:
        ids = [row["id"] for row in await db.fetch_all("SELECT id FROM recipes")]
        zeros: list[str] = []
        for servings in (1, 2, 3, 4, 6, 8, 12):
            for recipe_id in ids:
                scaled = await scale_recipe(db, recipe_id, servings)
                zeros += [
                    f"{scaled.name} x{servings}: {i.name}"
                    for i in scaled.ingredients
                    if i.quantity_display == "0"
                ]
        assert not zeros, zeros[:10]
    finally:
        await db.close()
