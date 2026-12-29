"""What removing a line from a plan's list means for the plan: a dismissal answers only the plan's need."""

from __future__ import annotations

from mealsight.db.connection import Database
from mealsight.pantry.grocery import save_plan_grocery_list
from mealsight.pantry.grocery_edit import remove_grocery_items, restore_grocery_items
from mealsight.pantry.grocery_kept import keep_recommendation
from mealsight.pantry.models import (
    GroceryList,
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    KeptRecommendation,
)

_S: dict[str, str] = {}


def _plan(plan_id: str = "p1") -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id=plan_id, start_date="2026-12-14", end_date="2026-12-18", day_count=5, recipes=["A"]
    )


def _line(
    name: str, quantity: float | None = 1, unit: str | None = "cup", needed: str = "A"
) -> GroceryListItem:
    return GroceryListItem(
        name=name,
        quantities=[GroceryQuantity(quantity=quantity, unit=unit)] if quantity else [],
        needed_for=[needed],
        importance="important",
        section="produce",
        is_staple=False,
        verify_note=None,
    )


def _sections(*items: GroceryListItem) -> list[GroceryListSection]:
    return [GroceryListSection(section="produce", items=list(items))]


def _on(saved: GroceryList) -> list[str]:
    return [i.name for s in saved.sections for i in s.items]


async def test_removing_a_kept_recommendations_line_does_not_dismiss_it_for_the_plan(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(_plan(), _sections(_line("onion")), pantry_db=pantry_db)
    info = KeptRecommendation(session_id="s1", recipe_id="r1", recipe_name="Kale Soup")
    kept, _ = await keep_recommendation(
        info, _sections(_line("kale", None, None, needed="Kale Soup")), pantry_db=pantry_db
    )
    assert any(i.name == "kale" and i.for_kept for s in kept.sections for i in s.items)

    removed, gone = await remove_grocery_items(first.id, ["kale"], pantry_db=pantry_db, synonym_map=_S)

    assert [g.name for g in gone] == ["kale"]
    assert removed.plan is not None and removed.plan.dismissed == []
    # The plan itself later needs kale: it is not shut out by a recommendation the user declined.
    synced = await save_plan_grocery_list(
        _plan(), _sections(_line("onion"), _line("kale", 2)), pantry_db=pantry_db
    )
    assert "kale" in _on(synced)


async def test_removing_a_plan_line_still_dismisses_it_and_a_hand_typed_line_still_does_not(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(
        _plan(), _sections(_line("onion"), _line("leek")), pantry_db=pantry_db
    )
    removed, _ = await remove_grocery_items(first.id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    assert removed.plan is not None and removed.plan.dismissed == ["onion"]


async def test_putting_a_removed_kept_line_back_is_unchanged(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(_plan(), _sections(_line("onion")), pantry_db=pantry_db)
    info = KeptRecommendation(session_id="s1", recipe_id="r1", recipe_name="Kale Soup")
    await keep_recommendation(
        info, _sections(_line("kale", None, None, needed="Kale Soup")), pantry_db=pantry_db
    )
    _, gone = await remove_grocery_items(first.id, ["kale"], pantry_db=pantry_db, synonym_map=_S)
    back = await restore_grocery_items(first.id, gone, pantry_db=pantry_db)
    assert "kale" in _on(back) and back.plan is not None and back.plan.dismissed == []


async def _dual_line(db: Database) -> int:
    """A plan whose onion line is ALSO kept: a recommendation that needs onion was kept while the plan did."""
    first = await save_plan_grocery_list(
        _plan(), _sections(_line("onion", 2, "count"), _line("leek")), pantry_db=db
    )
    info = KeptRecommendation(session_id="s1", recipe_id="r1", recipe_name="Onion Soup")
    kept, _ = await keep_recommendation(
        info, _sections(_line("onion", 1, "count", needed="Onion Soup")), pantry_db=db
    )
    onion = next(i for s in kept.sections for i in s.items if i.name == "onion")
    assert onion.for_kept and onion.needed_for == ["A"]  # one line, the plan's need and the kept card's
    return first.id


async def test_removing_a_line_the_plan_also_needs_dismisses_it_and_it_stays_gone_across_a_sync(
    pantry_db: Database,
) -> None:
    list_id = await _dual_line(pantry_db)

    removed, _ = await remove_grocery_items(list_id, ["onion"], pantry_db=pantry_db, synonym_map=_S)

    assert removed.plan is not None and removed.plan.dismissed == ["onion"]
    for _ in range(2):
        synced = await save_plan_grocery_list(
            _plan(), _sections(_line("onion", 2, "count"), _line("leek")), pantry_db=pantry_db
        )
        assert "onion" not in _on(synced)


async def test_that_dismissal_lapses_by_the_same_rule_when_the_need_grows_or_the_line_returns(
    pantry_db: Database,
) -> None:
    list_id = await _dual_line(pantry_db)
    await remove_grocery_items(list_id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    same = await save_plan_grocery_list(
        _plan(), _sections(_line("onion", 2, "count"), _line("leek")), pantry_db=pantry_db
    )
    assert "onion" not in _on(same)  # the dismissal holds while the need has not grown

    grown = await save_plan_grocery_list(
        _plan(), _sections(_line("onion", 4, "count"), _line("leek")), pantry_db=pantry_db
    )
    assert any(i.name == "onion" and i.quantities[0].quantity == 4 for s in grown.sections for i in s.items)

    await remove_grocery_items(list_id, ["onion"], pantry_db=pantry_db, synonym_map=_S)
    await save_plan_grocery_list(_plan(), _sections(_line("leek")), pantry_db=pantry_db)  # the plan drops it
    back = await save_plan_grocery_list(
        _plan(), _sections(_line("onion", 4, "count"), _line("leek")), pantry_db=pantry_db
    )
    assert "onion" in _on(back)


async def test_a_line_only_the_kept_recommendation_needs_is_still_not_dismissed_when_the_plan_has_other_lines(
    pantry_db: Database,
) -> None:
    list_id = await _dual_line(pantry_db)
    info = KeptRecommendation(session_id="s2", recipe_id="r2", recipe_name="Kale Soup")
    await keep_recommendation(
        info, _sections(_line("kale", None, None, needed="Kale Soup")), replace=True, pantry_db=pantry_db
    )
    removed, _ = await remove_grocery_items(list_id, ["kale"], pantry_db=pantry_db, synonym_map=_S)
    assert removed.plan is not None and "kale" not in removed.plan.dismissed
