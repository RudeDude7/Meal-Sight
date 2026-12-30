"""A grocery plan's JSON is held to its own rules where it is written, and undo cannot put back a bought
line.

The sequence that used to break it: remove a generated line, let a sync bring it back (the plan now needs
more), buy it, press the old undo. The line returned while plan.stocked still named it."""

from __future__ import annotations

import json
import random
from typing import Any

import pytest

from mealsight.config.settings import settings
from mealsight.db.connection import Database
from mealsight.pantry import plan_coherence
from mealsight.pantry.capture import ConfirmItem
from mealsight.pantry.edit import PantryEditError
from mealsight.pantry.grocery import (
    GroceryList,
    get_grocery_list,
    save_plan_grocery_list,
    set_grocery_item_checked,
)
from mealsight.pantry.grocery_edit import (
    _write,
    add_grocery_item,
    edit_grocery_item,
    remove_grocery_items,
    restore_grocery_items,
)
from mealsight.pantry.grocery_migrate import migrate_stored_lists
from mealsight.pantry.grocery_suggest import stock_grocery_items
from mealsight.pantry.models import (
    GroceryListItem,
    GroceryListSection,
    GroceryPlanInfo,
    GroceryQuantity,
    PlanAnswer,
)
from mealsight.pantry.plan_coherence import IncoherentPlan, coherent_plan, plan_problems, repaired

_SYN: dict[str, str] = {}


def _plan(**fields: Any) -> GroceryPlanInfo:
    return GroceryPlanInfo(
        plan_id="p1", start_date="2026-12-14", end_date="2026-12-18", day_count=5, recipes=["A"], **fields
    )


def _sections(**needs: float) -> list[GroceryListSection]:
    items = [
        GroceryListItem(
            name=name,
            quantities=[GroceryQuantity(quantity=quantity, unit="g")],
            needed_for=["A"],
            importance="important",
            section="pantry",
            is_staple=False,
            verify_note=None,
        )
        for name, quantity in needs.items()
    ]
    return [GroceryListSection(section="pantry", items=items)]


def _on(saved: GroceryList) -> list[str]:
    return [i.name for s in saved.sections for i in s.items]


def _answer(kind: str) -> PlanAnswer:
    return PlanAnswer(kind=kind, need=[GroceryQuantity(quantity=1, unit="g")], at="2026-12-29T10:00:00+00:00")  # type: ignore[arg-type]


def _buy(name: str) -> ConfirmItem:
    return ConfirmItem(name=name, quantity=500, unit="g", category="other")


# ---- bug 4: undo ----------------------------------------------------------------------------------------


async def _removed_then_back_then_bought(db: Database) -> tuple[int, list[GroceryListItem]]:
    first = await save_plan_grocery_list(_plan(), _sections(rice=100, lentil=100), pantry_db=db)
    _saved, gone = await remove_grocery_items(first.id, ["rice"], pantry_db=db, synonym_map=_SYN)
    # The plan now needs three times as much: the dismissal no longer applies and the line comes back.
    back = await save_plan_grocery_list(_plan(), _sections(rice=300, lentil=100), pantry_db=db)
    assert "rice" in _on(back)
    saved, _result, _skipped = await stock_grocery_items(first.id, [_buy("rice")], db, _SYN)
    assert "rice" not in _on(saved) and saved.plan is not None and "rice" in saved.plan.stocked
    return first.id, gone


async def test_an_undo_does_not_put_back_a_line_that_was_bought_since(pantry_db: Database) -> None:
    list_id, gone = await _removed_then_back_then_bought(pantry_db)

    saved = await restore_grocery_items(list_id, gone, pantry_db)

    assert "rice" not in _on(saved)
    assert saved.not_restored == ["rice"]
    assert saved.plan is not None and saved.plan.stocked == ["rice"]
    assert plan_problems(saved.plan, _on(saved)) == []


async def test_a_legitimate_undo_still_puts_the_line_back_and_clears_the_removal(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(_plan(), _sections(rice=100, lentil=100), pantry_db=pantry_db)
    _saved, gone = await remove_grocery_items(first.id, ["rice"], pantry_db=pantry_db, synonym_map=_SYN)
    assert _saved.plan is not None and _saved.plan.dismissed == ["rice"]

    restored = await restore_grocery_items(first.id, gone, pantry_db)

    assert sorted(_on(restored)) == ["lentil", "rice"]
    assert restored.not_restored == []
    assert restored.plan is not None and restored.plan.dismissed == [] and restored.plan.answers == {}


async def test_an_undo_of_two_lines_puts_back_only_the_one_not_bought(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(
        _plan(), _sections(rice=100, lentil=100, oats=100), pantry_db=pantry_db
    )
    _saved, gone = await remove_grocery_items(
        first.id, ["rice", "lentil"], pantry_db=pantry_db, synonym_map=_SYN
    )
    await save_plan_grocery_list(_plan(), _sections(rice=300, lentil=100, oats=100), pantry_db=pantry_db)
    await stock_grocery_items(first.id, [_buy("rice")], pantry_db, _SYN)

    restored = await restore_grocery_items(first.id, gone, pantry_db)

    assert sorted(_on(restored)) == ["lentil", "oats"] and restored.not_restored == ["rice"]


# ---- the other writer found by the same fuzz: a rename onto a bought or removed name --------------------


async def test_renaming_a_line_to_a_name_the_plan_has_bought_makes_it_the_users_own_line(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(
        _plan(), _sections(rice=100, lentil=100, oats=100), pantry_db=pantry_db
    )
    await stock_grocery_items(first.id, [_buy("rice")], pantry_db, _SYN)

    saved = await edit_grocery_item(first.id, "oats", {"name": "rice"}, pantry_db, _SYN)

    assert "rice" in _on(saved)
    assert saved.plan is not None and saved.plan.stocked == [] and "rice" not in saved.plan.answers
    assert plan_problems(saved.plan, _on(saved)) == []


async def test_renaming_a_line_to_a_name_the_user_removed_makes_it_the_users_own_line(
    pantry_db: Database,
) -> None:
    first = await save_plan_grocery_list(
        _plan(), _sections(rice=100, lentil=100, oats=100), pantry_db=pantry_db
    )
    await remove_grocery_items(first.id, ["rice"], pantry_db=pantry_db, synonym_map=_SYN)

    saved = await edit_grocery_item(first.id, "oats", {"name": "rice"}, pantry_db, _SYN)

    assert "rice" in _on(saved)
    assert saved.plan is not None and saved.plan.dismissed == [] and "rice" not in saved.plan.answers


# ---- the check itself -----------------------------------------------------------------------------------

INCOHERENT: list[tuple[str, dict[str, Any], list[str], str]] = [
    ("a name stocked twice", {"stocked": ["a", "a"]}, [], "more than once"),
    ("a name dismissed twice", {"dismissed": ["a", "a"]}, [], "more than once"),
    ("stocked and dismissed", {"stocked": ["a"], "dismissed": ["a"]}, [], "both stocked and dismissed"),
    ("stocked and still a line", {"stocked": ["a"]}, ["a"], "stocked but still a line"),
    ("dismissed and still a line", {"dismissed": ["a"]}, ["a"], "dismissed but still a line"),
    ("stocked_as for a name not stocked", {"stocked_as": {"a": "b"}}, [], "stocked_as names a"),
    ("an answer for nothing", {"answers": {"a": _answer("bought")}}, [], "answers names a"),
    (
        "a stocked name with a declined answer",
        {"stocked": ["a"], "answers": {"a": _answer("declined")}},
        [],
        "its answer is declined",
    ),
    (
        "a dismissed name with a bought answer",
        {"dismissed": ["a"], "answers": {"a": _answer("bought")}},
        [],
        "its answer is bought",
    ),
]


@pytest.mark.parametrize(("what", "fields", "lines", "word"), INCOHERENT, ids=[c[0] for c in INCOHERENT])
def test_each_incoherent_shape_is_found(
    what: str, fields: dict[str, Any], lines: list[str], word: str
) -> None:
    problems = plan_problems(_plan(**fields), lines)

    assert problems and any(word in p for p in problems)


@pytest.mark.parametrize(("what", "fields", "lines", "word"), INCOHERENT, ids=[c[0] for c in INCOHERENT])
def test_each_shape_is_refused_when_strict_and_repaired_and_logged_otherwise(
    monkeypatch: pytest.MonkeyPatch, what: str, fields: dict[str, Any], lines: list[str], word: str
) -> None:
    plan = _plan(**fields)
    with pytest.raises(IncoherentPlan, match="test_site"):
        coherent_plan(plan, lines, "test_site")

    monkeypatch.setattr(settings, "strict_invariants", False)
    logged: list[dict[str, Any]] = []
    monkeypatch.setattr(
        plan_coherence.logger, "error", lambda event, **kw: logged.append({"event": event, **kw})
    )
    fixed = coherent_plan(plan, lines, "test_site")

    assert plan_problems(fixed, lines) == []
    assert logged and logged[0]["where"] == "test_site" and logged[0]["problems"]


def test_a_repair_keeps_the_line_on_the_list_and_the_pantry_backed_fact() -> None:
    both_off_list = repaired(_plan(stocked=["a"], dismissed=["a"], answers={"a": _answer("bought")}), [])
    on_list = repaired(_plan(stocked=["a"], dismissed=["b"]), ["a", "b"])

    assert (
        both_off_list.stocked == ["a"] and both_off_list.dismissed == []
    )  # bought wins: the pantry holds it
    assert on_list.stocked == [] and on_list.dismissed == []  # a line that is on the list is neither


def test_a_coherent_plan_passes_unchanged() -> None:
    plan = _plan(
        stocked=["a"],
        dismissed=["b"],
        stocked_as={"a": "dried a"},
        answers={"a": _answer("bought"), "b": _answer("declined")},
    )

    assert plan_problems(plan, ["c"]) == []
    assert coherent_plan(plan, ["c"], "x") is plan


# ---- every writer goes through it -----------------------------------------------------------------------


async def _stored_plan(db: Database) -> str | None:
    row = await db.fetch_one("SELECT plan FROM grocery_lists WHERE status = 'active'")
    return None if row is None else row["plan"]


async def test_the_list_write_refuses_an_incoherent_plan_and_writes_nothing(pantry_db: Database) -> None:
    first = await save_plan_grocery_list(_plan(), _sections(rice=100), pantry_db=pantry_db)
    before = await _stored_plan(pantry_db)
    broken = _plan(stocked=["rice"], dismissed=["rice"])

    with pytest.raises(IncoherentPlan, match="grocery_edit._write"):
        await _write(pantry_db, first, [i for s in first.sections for i in s.items], broken)

    assert await _stored_plan(pantry_db) == before


async def test_the_list_write_repairs_it_when_not_strict(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "strict_invariants", False)
    first = await save_plan_grocery_list(_plan(), _sections(rice=100), pantry_db=pantry_db)

    saved = await _write(
        pantry_db,
        first,
        [i for s in first.sections for i in s.items],
        _plan(stocked=["rice"], dismissed=["rice"]),
    )

    assert saved.plan is not None and plan_problems(saved.plan, ["rice"]) == []
    stored = json.loads(str(await _stored_plan(pantry_db)))
    assert stored["stocked"] == [] and stored["dismissed"] == []


async def _store_broken_plan(db: Database) -> int:
    first = await save_plan_grocery_list(_plan(), _sections(rice=100, lentil=100), pantry_db=db)
    # The pantry holds lentil, so the sync keeps it stocked as well as dismissed (nothing else would heal it).
    await db.execute(
        "INSERT INTO pantry (name, quantity, unit, category) VALUES ('lentil', 1, 'bag', 'other')"
    )
    broken = _plan(stocked=["lentil"], dismissed=["lentil"])
    await db.execute("UPDATE grocery_lists SET plan = ? WHERE id = ?", (broken.model_dump_json(), first.id))
    return first.id


async def test_a_sync_that_meets_an_already_broken_plan_heals_it_or_refuses_it(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _store_broken_plan(pantry_db)
    with pytest.raises(IncoherentPlan, match="grocery._save_plan_list"):
        await save_plan_grocery_list(_plan(), _sections(rice=100, lentil=100), pantry_db=pantry_db)

    monkeypatch.setattr(settings, "strict_invariants", False)
    saved = await save_plan_grocery_list(_plan(), _sections(rice=100, lentil=100), pantry_db=pantry_db)

    assert saved.plan is not None and plan_problems(saved.plan, _on(saved)) == []


async def test_the_startup_migration_holds_a_plan_to_the_rules_too(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _store_broken_plan(pantry_db)
    with pytest.raises(IncoherentPlan, match="grocery_migrate"):
        await migrate_stored_lists(pantry_db, _SYN)

    monkeypatch.setattr(settings, "strict_invariants", False)
    await migrate_stored_lists(pantry_db, _SYN)

    current = await get_grocery_list(pantry_db=pantry_db)
    assert current is not None and current.plan is not None
    assert plan_problems(current.plan, _on(current)) == []


# ---- a seeded property test: no sequence of operations leaves an incoherent plan -------------------------

NAMES = ["flour", "rice", "milk", "onion", "tomato", "butter", "saffron", "lentil"]


@pytest.mark.parametrize("seed", range(1, 7))
async def test_no_sequence_of_list_operations_leaves_an_incoherent_plan(
    pantry_db: Database, seed: int
) -> None:
    rng = random.Random(seed)
    bin_: list[GroceryListItem] = []
    for step in range(80):
        op = rng.choice(
            ["sync", "sync", "stock", "stock", "remove", "restore", "restore", "rename", "add", "tick"]
        )
        current = await get_grocery_list(pantry_db=pantry_db)
        lines = [i for s in current.sections for i in s.items] if current else []
        try:
            if op == "sync":
                picks = rng.sample(NAMES, rng.randint(2, 6))
                needs = {n: float(rng.choice([50, 200, 500, 800])) for n in picks}
                await save_plan_grocery_list(_plan(), _sections(**needs), pantry_db=pantry_db)
            elif current is None:
                continue
            elif op == "stock" and lines:
                line = rng.choice(lines)
                await stock_grocery_items(current.id, [_buy(line.name)], pantry_db, _SYN)
            elif op == "remove" and lines:
                _saved, gone = await remove_grocery_items(
                    current.id, [rng.choice(lines).name], pantry_db=pantry_db, synonym_map=_SYN
                )
                bin_ += gone
            elif op == "restore" and bin_:
                await restore_grocery_items(current.id, [bin_.pop(rng.randrange(len(bin_)))], pantry_db)
            elif op == "rename" and lines:
                await edit_grocery_item(
                    current.id, rng.choice(lines).name, {"name": rng.choice(NAMES)}, pantry_db, _SYN
                )
            elif op == "add":
                await add_grocery_item(rng.choice(NAMES), pantry_db=pantry_db, synonym_map=_SYN)
            elif op == "tick" and lines:
                await set_grocery_item_checked(
                    current.id, rng.choice(lines).name, rng.random() < 0.5, pantry_db
                )
        except PantryEditError:
            pass  # a refusal (already on the list, not on the list) is allowed; storing nonsense is not
        after = await get_grocery_list(pantry_db=pantry_db)
        if after is not None and after.plan is not None:
            assert plan_problems(after.plan, _on(after)) == [], f"seed {seed} step {step} after {op}"
