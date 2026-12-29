"""scripts/harness_guard.py: a standalone harness pointed at the real databases is refused, not run."""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
LIVE = SCRIPTS.parent / "data"
VARIABLES = ("PANTRY_DB_PATH", "RECIPES_DB_PATH", "USER_INTELLIGENCE_DB_PATH")


def _run(code: str, env_overrides: dict[str, str | None]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in VARIABLES}
    env.update({k: v for k, v in env_overrides.items() if v is not None})
    prelude = f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import harness_guard\n"
    return subprocess.run(
        [sys.executable, "-c", prelude + code], capture_output=True, text=True, env=env, check=False
    )


def _scratch(tmp_path: Path) -> dict[str, str | None]:
    return {name: str(tmp_path / f"{name.lower()}.db") for name in VARIABLES}


def test_it_refuses_when_the_variables_are_not_set_because_unset_means_the_real_files(tmp_path: Path) -> None:
    result = _run("harness_guard.require_scratch()", {})
    assert result.returncode == 3 and "is not set" in result.stderr and "real data/" in result.stderr


def test_it_refuses_a_variable_pointing_into_data(tmp_path: Path) -> None:
    env = _scratch(tmp_path) | {"PANTRY_DB_PATH": str(LIVE / "pantry.db")}
    result = _run("harness_guard.require_scratch()", env)
    assert (
        result.returncode == 3
        and "PANTRY_DB_PATH" in result.stderr
        and "inside the real data/" in result.stderr
    )


def test_it_refuses_a_symlink_that_leads_into_data(tmp_path: Path) -> None:
    link = tmp_path / "innocent.db"
    link.symlink_to(LIVE / "recipes.db")
    result = _run("harness_guard.require_scratch()", _scratch(tmp_path) | {"RECIPES_DB_PATH": str(link)})
    assert result.returncode == 3 and "RECIPES_DB_PATH" in result.stderr


def test_it_runs_when_every_database_is_a_scratch_one(tmp_path: Path) -> None:
    result = _run("harness_guard.require_scratch(); print('ran')", _scratch(tmp_path))
    assert result.returncode == 0 and "ran" in result.stdout


def test_once_installed_nothing_can_open_a_file_in_data_even_by_a_hard_coded_path(tmp_path: Path) -> None:
    code = (
        "harness_guard.require_scratch()\n"
        "import sqlite3\n"
        f"sqlite3.connect({str(LIVE / 'pantry.db')!r})\n"
        "print('opened')\n"
    )
    result = _run(code, _scratch(tmp_path))
    assert result.returncode == 3 and "opened" not in result.stdout and "tried to open" in result.stderr


def test_the_same_goes_for_a_uri_and_for_aiosqlite(tmp_path: Path) -> None:
    uri = f"file:{LIVE / 'user_intelligence.db'}?mode=ro"
    code = f"harness_guard.require_scratch()\nimport sqlite3\nsqlite3.connect({uri!r}, uri=True)\n"
    assert _run(code, _scratch(tmp_path)).returncode == 3
    code = (
        f"harness_guard.require_scratch()\nimport aiosqlite\naiosqlite.connect({str(LIVE / 'pantry.db')!r})\n"
    )
    assert _run(code, _scratch(tmp_path)).returncode == 3


def test_a_scratch_file_is_opened_normally_with_the_guard_on(tmp_path: Path) -> None:
    code = (
        "harness_guard.require_scratch()\nimport sqlite3, os\n"
        "c = sqlite3.connect(os.environ['PANTRY_DB_PATH'])\n"
        "c.execute('create table t(x)')\nc.close()\nprint('ok')\n"
    )
    assert "ok" in _run(code, _scratch(tmp_path)).stdout


def test_scratch_copies_reads_what_is_in_the_wal_and_refuses_a_directory_inside_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location("harness_guard_under_test", SCRIPTS / "harness_guard.py")
    assert spec is not None and spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    live = tmp_path / "pretend_data"
    live.mkdir()
    monkeypatch.setattr(guard, "LIVE_DIR", live.resolve())
    source = sqlite3.connect(live / "pantry.db")
    source.execute("pragma journal_mode=wal")
    source.execute("create table t(id integer primary key, v text)")
    source.commit()
    source.execute("pragma wal_checkpoint(truncate)")
    source.execute("pragma wal_autocheckpoint=0")
    source.executemany("insert into t(v) values (?)", [("a",), ("b",)])
    source.commit()  # these two rows exist only in the -wal file
    try:
        with pytest.raises(SystemExit):
            guard.scratch_copies(live / "inside")
        for name in VARIABLES:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setattr(guard, "_installed", True)  # do not patch this test process's sqlite3
        made = guard.scratch_copies(tmp_path / "scratch")
        copy = sqlite3.connect(made["PANTRY_DB_PATH"])
        assert copy.execute("select count(*) from t").fetchone()[0] == 2
        copy.close()
    finally:
        source.close()
