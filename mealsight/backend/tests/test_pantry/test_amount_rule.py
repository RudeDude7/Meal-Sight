"""The container rule has ONE definition, and every write to a pantry row's amount columns is held to it.

    untracked row: quantity is a number above 0, or None ("I don't know"), and None stays None
    tracked row:   package_amount, package_unit (g/ml) and remaining_amount all set, and
                   quantity = ceil(remaining_amount / package_amount), derived and never taken on trust

settle_amounts is that rule; the tests below are the reproductions of the three ways a path used to break it
(a count removal on a tracked row, blank plus blank, a fractional container count with a size), what must not
have changed, and a seeded property test that runs every kind of write and checks every row after each one."""

from __future__ import annotations

import contextlib
import random
import sqlite3
from typing import Any

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.amounts import IncoherentAmounts, amounts_problems, settle_amounts
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import PantryEditError, delete_items_by_id, edit_pantry_item
from mealsight.pantry.models import PantryItemInput, RemovalItemInput
from mealsight.pantry.remove import remove_items
from mealsight.pantry.update import update_pantry
from mealsight.pantry.waste import log_waste

_S: dict[str, str] = {}


async def _rows(db: Database) -> list[dict[str, Any]]:
    return [dict(r) for r in await db.fetch_all("SELECT * FROM pantry ORDER BY id")]


async def _row(db: Database, name: str) -> dict[str, Any] | None:
    row = await db.fetch_one("SELECT * FROM pantry WHERE name = ?", (name,))
    return None if row is None else dict(row)


async def _add(db: Database, name: str, quantity: float | None, unit: str | None = None, **kw: Any) -> None:
    result = await confirm_items(
        [ConfirmItem(name=name, quantity=quantity, unit=unit, category="other", **kw)],
        pantry_db=db,
        synonym_map=_S,
    )
    assert result.failed_count == 0, result.outcomes


async def _tracked(db: Database, name: str = "olive oil", containers: float = 3, size: float = 1000) -> None:
    await _add(db, name, containers, "bottle", package_amount=size, package_amount_unit="ml")


async def _logs(db: Database, table: str) -> list[dict[str, Any]]:
    return [dict(r) for r in await db.fetch_all(f"SELECT * FROM {table} ORDER BY id")]  # noqa: S608


# ---- the rule itself ------------------------------------------------------------------------------------


def test_an_untracked_row_keeps_its_quantity_and_unknown_stays_unknown() -> None:
    kw: dict[str, Any] = {"package_amount": None, "package_unit": None, "remaining_amount": None}
    assert settle_amounts(quantity=2.5, **kw).quantity == 2.5
    assert settle_amounts(quantity=None, **kw).quantity is None
    assert settle_amounts(quantity=3, sizes_differ=1, **kw).sizes_differ is None  # nothing to differ


@pytest.mark.parametrize("bad", [0.0, -1.0, float("inf"), float("nan")])
def test_a_quantity_that_is_not_above_zero_is_refused_not_stored(bad: float) -> None:
    with pytest.raises(IncoherentAmounts):
        settle_amounts(quantity=bad, package_amount=None, package_unit=None, remaining_amount=None)


def test_a_tracked_row_derives_its_quantity_and_ignores_the_one_it_was_given() -> None:
    kw: dict[str, Any] = {"package_amount": 200.0, "package_unit": "ml"}
    assert settle_amounts(quantity=0.5, remaining_amount=100.0, **kw).quantity == 1
    assert settle_amounts(quantity=99, remaining_amount=400.0, **kw).quantity == 2
    assert settle_amounts(quantity=None, remaining_amount=401.0, **kw).quantity == 3
    assert (
        settle_amounts(quantity=1, remaining_amount=100.004, **kw).remaining_amount == 100.0
    )  # the 0.01 grid


@pytest.mark.parametrize(
    "columns",
    [
        {"package_amount": 200.0, "package_unit": None, "remaining_amount": 100.0},
        {"package_amount": None, "package_unit": "ml", "remaining_amount": 100.0},
        {"package_amount": 200.0, "package_unit": "ml", "remaining_amount": None},
        {"package_amount": 200.0, "package_unit": "cup", "remaining_amount": 100.0},
        {"package_amount": 0.0, "package_unit": "ml", "remaining_amount": 100.0},
        {"package_amount": 200.0, "package_unit": "ml", "remaining_amount": 0.0},
        {"package_amount": 200.0, "package_unit": "ml", "remaining_amount": -5.0},
    ],
)
def test_a_row_that_cannot_be_coherent_is_refused(columns: dict[str, Any]) -> None:
    with pytest.raises(IncoherentAmounts):
        settle_amounts(quantity=1, **columns)


def test_stored_rows_are_checked_against_the_same_rule() -> None:
    good = {
        "quantity": 2.0,
        "package_amount": 1000.0,
        "package_unit": "ml",
        "remaining_amount": 1500.0,
        "sizes_differ": None,
    }
    assert amounts_problems(good) == []
    assert amounts_problems({**good, "quantity": 3.0})  # the three containers' worth is not what is left
    assert amounts_problems({**good, "quantity": 0.5, "remaining_amount": 100.0})  # half a container
    assert amounts_problems({**good, "package_amount": None})  # an amount with no size
    unknown = {
        **good,
        "quantity": None,
        "package_amount": None,
        "package_unit": None,
        "remaining_amount": None,
    }
    assert amounts_problems(unknown) == []
    assert amounts_problems({**unknown, "quantity": 0.0})  # zero is not unknown


# ---- reproduction 1: a count removal on a tracked row ---------------------------------------------------


async def test_a_count_removal_from_a_tracked_row_takes_that_share_of_what_is_left(
    pantry_db: Database,
) -> None:
    await _tracked(pantry_db)  # 3 x 1000 ml, 3000 ml

    result = await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=1.0, used_for_recipe="stew")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    row = await _row(pantry_db, "olive oil")
    assert row is not None and (row["quantity"], row["remaining_amount"]) == (
        2.0,
        2000.0,
    )  # not 2 against 3000
    assert amounts_problems(row) == []
    detail = result.details[0]
    assert (detail.quantity_requested, detail.quantity_removed, detail.discrepancy) == (1.0, 1.0, 0.0)
    log = (await _logs(pantry_db, "consumption_log"))[-1]
    assert (log["item_name"], log["quantity_used"], log["unit"], log["used_for_recipe"]) == (
        "olive oil",
        1000.0,
        "ml",
        "stew",
    )


async def test_a_partial_container_count_never_leaves_half_a_container(pantry_db: Database) -> None:
    await _add(pantry_db, "butter", 1, "block", package_amount=1000, package_amount_unit="g")
    await remove_items(
        [RemovalItemInput(name="butter", quantity_used=0.5)], pantry_db=pantry_db, synonym_map=_S
    )

    row = await _row(pantry_db, "butter")
    assert row is not None and (row["quantity"], row["remaining_amount"]) == (1.0, 500.0)  # not 0.5
    assert amounts_problems(row) == []


async def test_the_share_follows_what_is_actually_left_not_what_the_containers_could_hold(
    pantry_db: Database,
) -> None:
    await _tracked(pantry_db)
    await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=0, amount_used=500, amount_unit="ml")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )  # 2500 ml left over 3 containers

    await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=1)], pantry_db=pantry_db, synonym_map=_S
    )

    row = await _row(pantry_db, "olive oil")
    assert row is not None and row["remaining_amount"] == pytest.approx(1666.67, abs=0.01)
    assert row["quantity"] == 2.0 and amounts_problems(row) == []


async def test_taking_every_container_deletes_the_row_and_more_than_there_are_clamps(
    pantry_db: Database,
) -> None:
    await _tracked(pantry_db, containers=2)

    result = await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=5)], pantry_db=pantry_db, synonym_map=_S
    )

    assert await _row(pantry_db, "olive oil") is None
    detail = result.details[0]
    assert detail.deleted and detail.quantity_removed == 2.0 and detail.discrepancy == 3.0


async def test_log_waste_of_part_of_a_tracked_row_leaves_it_coherent(pantry_db: Database) -> None:
    await _tracked(pantry_db)  # the exact call that left "2 containers, 3000 ml left"

    await log_waste("olive oil", 1, None, "expired", pantry_db=pantry_db, synonym_map=_S)

    row = await _row(pantry_db, "olive oil")
    assert row is not None and (row["quantity"], row["remaining_amount"]) == (2.0, 2000.0)
    assert amounts_problems(row) == []


async def test_throwing_out_the_whole_row_as_the_pantry_page_does_still_deletes_it(
    pantry_db: Database,
) -> None:
    await _tracked(pantry_db)

    result = await log_waste("olive oil", 3, "bottle", "expired", pantry_db=pantry_db, synonym_map=_S)

    assert await _row(pantry_db, "olive oil") is None and result.removal.deleted


async def test_removing_nothing_from_a_tracked_row_changes_and_logs_nothing(pantry_db: Database) -> None:
    await _tracked(pantry_db)
    before = await _row(pantry_db, "olive oil")

    await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=0.0)], pantry_db=pantry_db, synonym_map=_S
    )

    assert await _row(pantry_db, "olive oil") == before
    assert await _logs(pantry_db, "consumption_log") == []


# ---- reproduction 2: blank plus blank ---------------------------------------------------------------


async def test_an_unknown_quantity_stays_unknown_through_a_photo_sighting(pantry_db: Database) -> None:
    await update_pantry(
        [PantryItemInput(name="tahini", quantity=None, unit=None, category="condiment")], pantry_db, _S
    )
    await update_pantry(
        [PantryItemInput(name="tahini", quantity=None, unit=None, category="condiment")], pantry_db, _S
    )

    row = await _row(pantry_db, "tahini")
    assert row is not None and row["quantity"] is None  # not 0.0


async def test_an_unknown_quantity_stays_unknown_through_a_typed_re_add(pantry_db: Database) -> None:
    await _add(pantry_db, "tahini", None, "jar")
    await _add(pantry_db, "tahini", None, "jar")

    row = await _row(pantry_db, "tahini")
    assert row is not None and row["quantity"] is None and amounts_problems(row) == []


async def test_unknown_plus_a_known_amount_is_the_known_amount_and_known_plus_blank_is_unchanged(
    pantry_db: Database,
) -> None:
    await _add(pantry_db, "tahini", None, "jar")
    await _add(pantry_db, "tahini", 2, "jar")
    assert (await _row(pantry_db, "tahini") or {})["quantity"] == 2.0  # that much is sure

    await _add(pantry_db, "tahini", None, "jar")
    assert (await _row(pantry_db, "tahini") or {})["quantity"] == 2.0  # a blank adds nothing


async def test_removing_from_an_unknown_quantity_row_logs_unknown_not_zero(pantry_db: Database) -> None:
    await _add(pantry_db, "tahini", None, "jar")

    await remove_items(
        [RemovalItemInput(name="tahini", quantity_used=1)], pantry_db=pantry_db, synonym_map=_S
    )

    assert [r["quantity_used"] for r in await _logs(pantry_db, "consumption_log")] == [None]


async def test_waste_of_an_unknown_amount_is_logged_unknown_and_a_stated_amount_as_stated(
    pantry_db: Database,
) -> None:
    await _add(pantry_db, "tahini", None, "jar")
    await _add(pantry_db, "milk", 2, "carton")

    await log_waste(
        "tahini", 0, "jar", "expired", pantry_db=pantry_db, synonym_map=_S
    )  # what the Pantry sends
    await log_waste("milk", 1, "carton", "expired", pantry_db=pantry_db, synonym_map=_S)

    assert [(r["item_name"], r["quantity_wasted"]) for r in await _logs(pantry_db, "waste_log")] == [
        ("tahini", None),
        ("milk", 1.0),
    ]


# ---- reproduction 3: a fractional container count with a size -----------------------------------------


async def test_half_a_bottle_of_a_given_size_is_one_container_with_half_in_it(pantry_db: Database) -> None:
    await _add(pantry_db, "olive oil", 0.5, None, package_amount=200, package_amount_unit="ml")

    row = await _row(pantry_db, "olive oil")
    assert row is not None
    assert (row["quantity"], row["package_amount"], row["remaining_amount"]) == (1.0, 200.0, 100.0)
    assert amounts_problems(row) == []


async def test_adding_to_a_tracked_row_keeps_the_count_the_rule_gives(pantry_db: Database) -> None:
    await _add(pantry_db, "olive oil", 1, "bottle", package_amount=200, package_amount_unit="ml")
    await _add(pantry_db, "olive oil", 0.5, "bottle", package_amount=200, package_amount_unit="ml")

    row = await _row(pantry_db, "olive oil")
    assert row is not None and (row["quantity"], row["remaining_amount"]) == (2.0, 300.0)
    assert amounts_problems(row) == []


# ---- the edit path is held to the rule even if its own working-out slips -----------------------------------


@pytest.mark.parametrize(
    ("worked_out", "stored"),
    [
        ((5.0, 100.0, "g", 150.0), (2.0, 100.0, "g", 150.0)),  # a count that disagrees with what is left
        ((2.0, 100.0, None, 50.0), None),  # an amount with no unit: refused, nothing written
        ((2.0, 100.0, "g", 0.0), None),  # a tracked row with nothing left: refused, nothing written
    ],
)
async def test_an_edit_is_settled_by_the_rule_whatever_it_worked_out(
    pantry_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    worked_out: tuple[Any, ...],
    stored: tuple[Any, ...] | None,
) -> None:
    import mealsight.pantry.edit as edit_module

    await _tracked(pantry_db, "olive oil", containers=1, size=100)
    before = await _row(pantry_db, "olive oil")
    assert before is not None
    monkeypatch.setattr(edit_module, "_resolve_amounts", lambda *_a, **_k: worked_out)

    if stored is None:
        with pytest.raises(PantryEditError):
            await edit_pantry_item(int(before["id"]), {"quantity": 2}, pantry_db=pantry_db, synonym_map=_S)
        assert await _row(pantry_db, "olive oil") == before
    else:
        await edit_pantry_item(int(before["id"]), {"quantity": 2}, pantry_db=pantry_db, synonym_map=_S)
        row = await _row(pantry_db, "olive oil")
        assert row is not None
        assert (
            row["quantity"],
            row["package_amount"],
            row["package_unit"],
            row["remaining_amount"],
        ) == stored
        assert amounts_problems(row) == []


# ---- one row per name: the write that loses a race becomes a merge ---------------------------------------


async def test_an_insert_that_loses_a_race_for_a_name_is_run_again_as_a_sighting_of_that_row(
    pantry_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await update_pantry([_photo("tomato", 2)], pantry_db=pantry_db, synonym_map=_S)
    real = pantry_db.fetch_one
    looked: list[str] = []

    async def blind_once(query: str, params: Any = ()) -> Any:
        # The first look for the row finds nothing (another request has not inserted it yet, from this
        # call's point of view), so the insert is attempted and the database refuses the second row.
        if "FROM pantry WHERE name = ?" in query and not looked:
            looked.append(query)
            return None
        return await real(query, params)

    monkeypatch.setattr(pantry_db, "fetch_one", blind_once)

    result = await update_pantry([_photo("tomato", 3)], pantry_db=pantry_db, synonym_map=_S)

    assert looked  # the race was set up
    rows = await _rows(pantry_db)
    assert [(r["name"], r["quantity"]) for r in rows] == [("tomato", 5.0)]  # merged, not duplicated or lost
    assert (result.added_count, result.updated_count) == (0, 1)


async def test_the_database_refuses_a_second_row_for_a_name_whatever_the_writer(pantry_db: Database) -> None:
    await update_pantry([_photo("tomato", 2)], pantry_db=pantry_db, synonym_map=_S)

    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        await pantry_db.execute(
            "INSERT INTO pantry (name, quantity, unit, category) VALUES ('tomato', 1, 'count', 'vegetable')"
        )


@pytest.mark.parametrize("seen", [0.0, -1.0])
async def test_a_sighting_with_no_countable_quantity_is_stored_as_unknown_not_as_zero(
    pantry_db: Database, seen: float
) -> None:
    await update_pantry([_photo("tomato", seen)], pantry_db=pantry_db, synonym_map=_S)

    assert [(r["name"], r["quantity"]) for r in await _rows(pantry_db)] == [("tomato", None)]


def _photo(name: str, quantity: float) -> PantryItemInput:
    return PantryItemInput(name=name, quantity=quantity, unit="count", category="vegetable")


# ---- what must not have changed -----------------------------------------------------------------------


async def test_counting_down_an_untracked_row_is_exactly_as_it_was(pantry_db: Database) -> None:
    await _add(pantry_db, "egg", 3, "count")

    result = await remove_items(
        [RemovalItemInput(name="egg", quantity_used=1, used_for_recipe="omelette")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    assert (await _row(pantry_db, "egg") or {})["quantity"] == 2.0
    detail = result.details[0]
    assert (detail.quantity_removed, detail.quantity_remaining, detail.discrepancy) == (1.0, 2.0, 0.0)
    log = (await _logs(pantry_db, "consumption_log"))[-1]
    assert (log["quantity_used"], log["unit"], log["used_for_recipe"]) == (1.0, None, "omelette")


async def test_an_untracked_row_still_clamps_deletes_and_drops_countable_tails(pantry_db: Database) -> None:
    await _add(pantry_db, "egg", 2, "count")
    over = await remove_items(
        [RemovalItemInput(name="egg", quantity_used=5)], pantry_db=pantry_db, synonym_map=_S
    )
    assert await _row(pantry_db, "egg") is None
    assert (over.details[0].quantity_removed, over.details[0].discrepancy, over.details[0].deleted) == (
        2.0,
        3.0,
        True,
    )

    await _add(pantry_db, "tomato", 1, "count")
    await remove_items(
        [RemovalItemInput(name="tomato", quantity_used=0.97)], pantry_db=pantry_db, synonym_map=_S
    )
    assert await _row(pantry_db, "tomato") is None  # a countable tail under 1/16 is used up


async def test_the_gram_branch_for_a_tracked_row_is_unchanged(pantry_db: Database) -> None:
    await _tracked(pantry_db, containers=1, size=450)

    await remove_items(
        [RemovalItemInput(name="olive oil", quantity_used=0, amount_used=128.5, amount_unit="ml")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    row = await _row(pantry_db, "olive oil")
    assert row is not None and (row["quantity"], row["remaining_amount"]) == (1.0, 321.5)


# ---- every path, held to the rule -----------------------------------------------------------------------

NAMES = ["flour", "rice", "milk", "olive oil", "egg", "tomato", "butter"]
UNITS = [None, "bag", "jar", "count", "carton", "box"]
CATS = ["other", "grain", "dairy", "vegetable", "protein"]


async def _step(db: Database, rng: random.Random) -> None:
    op = rng.choice(["add", "add", "add", "replace", "edit", "edit", "remove", "remove", "waste", "delete"])
    name = rng.choice(NAMES)
    if op in ("add", "replace"):
        tracked = rng.random() < 0.6
        await confirm_items(
            [
                ConfirmItem(
                    name=name,
                    quantity=rng.choice([None, 1, 1, 2, 3, 0.5])
                    if not tracked or rng.random() < 0.7
                    else None,
                    unit=rng.choice(UNITS),
                    category=rng.choice(CATS),
                    mode=op,  # type: ignore[arg-type]
                    package_amount=rng.choice([200, 450, 500, 1000]) if tracked else None,
                    package_amount_unit=rng.choice(["g", "g", "ml"]) if tracked else None,
                )
            ],
            pantry_db=db,
            synonym_map=_S,
        )
    elif op == "edit":
        rows = await db.fetch_all("SELECT id FROM pantry")
        if not rows:
            return
        changes: dict[str, Any] = {}
        for key, choices in (
            ("quantity", [None, 1, 2, 3, 0.5, 4]),
            ("unit", UNITS),
            ("package_amount", [None, 200, 450, 500, 1000]),
            ("remaining_amount", [None, 50, 120, 300, 450, 900, 1500]),
            ("package_unit", [None, "g", "ml"]),
        ):
            if rng.random() < 0.35:
                changes[key] = rng.choice(choices)
        if changes:
            await edit_pantry_item(rng.choice(rows)["id"], changes, pantry_db=db, synonym_map=_S)
    elif op == "remove":
        by_amount = rng.random() < 0.5
        await remove_items(
            [
                RemovalItemInput(
                    name=name,
                    quantity_used=rng.choice([0.25, 0.5, 1, 2, 5]),
                    used_for_recipe="fuzz",
                    amount_used=rng.choice([10, 50, 150, 400, 1200]) if by_amount else None,
                    amount_unit=rng.choice(["g", "ml"]) if by_amount else None,
                )
            ],
            pantry_db=db,
            synonym_map=_S,
        )
    elif op == "waste":
        await log_waste(name, rng.choice([0, 1, 2]), None, "expired", pantry_db=db, synonym_map=_S)
    else:
        rows = await db.fetch_all("SELECT id FROM pantry")
        if rows:
            await delete_items_by_id([rng.choice(rows)["id"]], pantry_db=db)


def _problems(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    found: list[tuple[Any, ...]] = []
    seen: dict[str, int] = {}
    for row in rows:
        seen[row["name"]] = seen.get(row["name"], 0) + 1
        found += [(row["id"], row["name"], problem) for problem in amounts_problems(row)]
    found += [("duplicate name", name) for name, n in seen.items() if n > 1]
    return found


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
async def test_no_write_path_leaves_a_row_that_breaks_the_rule(pantry_db: Database, seed: int) -> None:
    rng = random.Random(seed)
    for step in range(120):
        before = await _rows(pantry_db)
        with contextlib.suppress(
            PantryEditError, ValueError
        ):  # a refusal is allowed; storing nonsense is not
            await _step(pantry_db, rng)
        problems = _problems(await _rows(pantry_db))
        assert problems == [], f"seed {seed}, step {step}: {problems}; rows before: {before}"
