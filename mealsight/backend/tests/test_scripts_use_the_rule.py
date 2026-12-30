"""The scripts that seed or reshape a pantry go through the container rule instead of writing SQL that
happens to comply. Each is checked two ways: what it leaves behind satisfies the rule, and it is seen to
call the rule."""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from eval.isolation import IsolatedWorld, PantrySeed
from mealsight.db.connection import SCHEMA_DIR
from mealsight.pantry import amounts
from mealsight.pantry.amounts import IncoherentAmounts, amounts_problems

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_script_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _pantry_file(tmp_path: Path) -> Path:
    path = tmp_path / "pantry.db"
    connection = sqlite3.connect(path)
    connection.executescript((SCHEMA_DIR / "pantry.sql").read_text())
    connection.close()
    return path


def _rows(path: Path) -> list[dict[str, Any]]:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in connection.execute("SELECT * FROM pantry ORDER BY id")]
    finally:
        connection.close()


# ---- scripts/prepare_test_session.py --top-up -----------------------------------------------------------


def _top_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, Path, list[str]]:
    module = _script("prepare_test_session")
    path = _pantry_file(tmp_path)
    monkeypatch.setenv("PANTRY_DB_PATH", str(path))
    failing = [
        module.Check("rows with a container amount", False, "0 rows", "needs", hard=False),
        module.Check("a container under 15% full", False, "none", "needs"),
        module.Check("an expired item", False, "none", "needs"),
        module.Check("a vision-garbled name", False, "none", "needs"),
    ]
    return module, path, module.top_up(module.State(), failing)


def test_the_rows_top_up_inserts_satisfy_the_container_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _module, path, done = _top_up(tmp_path, monkeypatch)

    rows = _rows(path)
    assert len(done) >= 4 and len(rows) >= 4
    assert [(r["name"], amounts_problems(r)) for r in rows if amounts_problems(r)] == []
    assert any(r["package_amount"] is not None for r in rows)  # the container rows were among them
    assert len({r["name"] for r in rows}) == len(rows)


def test_top_up_settles_every_row_through_the_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _script("prepare_test_session")
    calls: list[dict[str, Any]] = []
    real = amounts.settle_amounts

    def spy(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(module, "settle_amounts", spy)
    path = _pantry_file(tmp_path)
    monkeypatch.setenv("PANTRY_DB_PATH", str(path))
    checks = [
        module.Check("an expired item", False, "none", "needs"),
        module.Check("a vision-garbled name", False, "none", "n"),
    ]
    module.top_up(module.State(), checks)

    assert len(calls) == len(_rows(path)) == 2


def test_a_test_row_the_rule_would_not_store_stops_the_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _script("prepare_test_session")
    path = _pantry_file(tmp_path)
    monkeypatch.setenv("PANTRY_DB_PATH", str(path))

    def refuse(**_kwargs: Any) -> Any:
        raise IncoherentAmounts("no")

    monkeypatch.setattr(module, "settle_amounts", refuse)

    with pytest.raises(module.HardFailure):
        module.top_up(module.State(), [module.Check("an expired item", False, "none", "needs")])
    assert _rows(path) == []


# ---- scripts/seed_plan_demo.py: one lime ----------------------------------------------------------------


def _lime(tmp_path: Path, **columns: Any) -> sqlite3.Connection:
    connection = sqlite3.connect(_pantry_file(tmp_path))
    fields = {"name": "lime", "category": "fruit", "quantity": 4.0, **columns}
    connection.execute(
        f"INSERT INTO pantry ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",  # noqa: S608
        tuple(fields.values()),
    )
    return connection


def _lime_row(connection: sqlite3.Connection) -> tuple[Any, ...]:
    return connection.execute(
        "SELECT quantity, package_amount, package_unit, remaining_amount FROM pantry WHERE name = 'lime'"
    ).fetchone()


def test_one_lime_by_count_is_set_to_one(tmp_path: Path) -> None:
    connection = _lime(tmp_path)
    _script("seed_plan_demo").trim_lime_to_one(connection)
    assert _lime_row(connection) == (1.0, None, None, None)


def test_one_lime_with_a_container_amount_is_cut_to_one_containers_worth_and_the_count_follows(
    tmp_path: Path,
) -> None:
    connection = _lime(tmp_path, quantity=3.0, package_amount=100.0, package_unit="g", remaining_amount=250.0)
    _script("seed_plan_demo").trim_lime_to_one(
        connection
    )  # the old statement set quantity alone and the trigger refuses it
    assert _lime_row(connection) == (1.0, 100.0, "g", 100.0)


@pytest.mark.parametrize("quantity", [1.0, None])
def test_a_lime_already_at_one_or_unknown_is_left_alone(tmp_path: Path, quantity: float | None) -> None:
    connection = _lime(tmp_path, quantity=quantity)
    before = _lime_row(connection)

    _script("seed_plan_demo").trim_lime_to_one(connection)

    assert _lime_row(connection) == before


def test_no_lime_is_not_an_error(tmp_path: Path) -> None:
    connection = sqlite3.connect(_pantry_file(tmp_path))
    _script("seed_plan_demo").trim_lime_to_one(connection)


# ---- the evaluation seeder -----------------------------------------------------------------------------


async def test_the_evaluation_seeder_refuses_a_quantity_the_rule_would_not_store() -> None:
    world = IsolatedWorld()
    try:
        await world.reset()
        with pytest.raises(IncoherentAmounts):
            await world.seed_pantry([PantrySeed("thyme", quantity=0)])
        await world.seed_pantry([PantrySeed("thyme", quantity=2)])
        assert world.pantry_db is not None
        row = await world.pantry_db.fetch_one("SELECT quantity FROM pantry WHERE name = 'thyme'")
        assert row is not None and row["quantity"] == 2
    finally:
        await world.cleanup()
