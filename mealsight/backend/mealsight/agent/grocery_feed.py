"""What a recipe hands the grocery list: one definition, used by a recommendation and by a meal plan.

Both surfaces build their list with pantry.create_grocery_list. This is the part that decides WHAT goes into
it for one recipe, so the two cannot disagree about what to buy: the lines that are missing outright, plus the
lines that are only covered by a substitute or a less specific pantry item (kept, with a note saying so,
instead of being left off).
"""

from __future__ import annotations

from typing import Any


def grocery_ingredients(entry: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every ingredient the user still has to ACT on for this recipe: what is missing outright, plus
    what is only covered by a substitute or a less specific pantry item. The covered ones used to be
    left off, so a recipe could show butter as "Missing" while the grocery list never mentioned it.
    They carry a covered_note, so the list can say "you have olive oil for this" instead of
    pretending the user has none of it."""
    entry = entry or {}
    ingredients: list[dict[str, Any]] = []

    def add(name: Any, importance: Any, covered_note: str | None) -> None:
        if name:
            ingredients.append(
                {
                    "name": name,
                    "quantity": None,
                    "unit": None,
                    "importance": importance or "important",
                    "covered_note": covered_note,
                }
            )

    for item in entry.get("missing_items") or []:
        if isinstance(item, dict):
            add(item.get("name"), item.get("importance"), None)
    for item in entry.get("substitutable_items") or []:
        if isinstance(item, dict) and item.get("substitute"):
            note = (
                f"Covered by the {item['substitute']} in your pantry ({item.get('ratio')}). "
                f"Only buy {item.get('original')} if you would rather not substitute."
            )
            add(item.get("original"), item.get("importance"), note)
    for item in entry.get("partial_matches") or []:
        if isinstance(item, dict) and item.get("pantry_match"):
            note = (
                f"Covered by the {item['pantry_match']} in your pantry, a less specific form. "
                f"Buy {item.get('name')} if the recipe needs that exact kind."
            )
            add(item.get("name"), item.get("importance"), note)
    return ingredients
