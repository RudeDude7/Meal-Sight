"""scripts/prepare_test_session.py leaves a state worth testing: no exhaust, and nothing pre-exercised."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from mealsight.db.connection import SCHEMA_DIR
from tests.test_scripts_use_the_rule import _script

UUID = "b3a5519b-e7bf-4b90-8a7c-ae8f12345678"


def _databases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[sqlite3.Connection, sqlite3.Connection]:
    pantry, user = tmp_path / "pantry.db", tmp_path / "user_intelligence.db"
    for path, schema in ((pantry, "pantry.sql"), (user, "user_intelligence.sql")):
        connection = sqlite3.connect(path)
        connection.executescript((SCHEMA_DIR / schema).read_text())
        connection.close()
    monkeypatch.setenv("PANTRY_DB_PATH", str(pantry))
    monkeypatch.setenv("USER_INTELLIGENCE_DB_PATH", str(user))
    return sqlite3.connect(pantry), sqlite3.connect(user)


def _trace(user: sqlite3.Connection, trace: str | None) -> None:
    user.execute("INSERT INTO interaction_history (trace_id, modalities) VALUES (?, ?)", (trace, '["text"]'))


def test_exhaust_is_removed_real_history_stays_and_the_active_list_is_retired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _script("prepare_test_session")
    pantry, user = _databases(tmp_path, monkeypatch)
    pantry.execute("INSERT INTO waste_log (item_name, reason) VALUES ('test expired milk', 'expired')")
    pantry.execute("INSERT INTO waste_log (item_name, reason) VALUES ('spinach', 'spoiled')")
    pantry.execute(
        "INSERT INTO grocery_lists (status, items, plan) VALUES ('active', '[]', ?)",
        ('{"stocked": ["yeast"]}',),
    )
    pantry.execute("INSERT INTO grocery_lists (status, items) VALUES ('recommendation', '[]')")
    pantry.execute(
        "INSERT INTO kept_recommendation (id, session_id, recipe_id, recipe_name, item_names) "
        "VALUES (1, 's', 'r', 'R', '[]')"
    )
    pantry.execute("INSERT INTO grocery_dismissed (name) VALUES ('milk')")
    for trace in (
        "eval-dimension2-d2_55",
        "timing-AFTER",
        "disc",
        "dfy",
        "readme-refusal",
        None,
        UUID,
        UUID.replace("b3", "c4"),
    ):
        _trace(user, trace)
    pantry.commit()
    user.commit()

    done = module.clean_session_data()

    assert done == {
        "test_waste_rows": 1,
        "history_removed": 6,
        "history_kept": 2,
        "lists_retired": 1,
        "kept_cleared": 1,
    }
    assert [r[0] for r in pantry.execute("SELECT item_name FROM waste_log")] == ["spinach"]
    assert [r[0] for r in pantry.execute("SELECT status FROM grocery_lists ORDER BY id")] == [
        "replaced",
        "recommendation",
    ]
    assert pantry.execute("SELECT COUNT(*) FROM kept_recommendation").fetchone()[0] == 0
    assert pantry.execute("SELECT COUNT(*) FROM grocery_dismissed").fetchone()[0] == 0
    assert sorted(r[0] for r in user.execute("SELECT trace_id FROM interaction_history")) == sorted(
        [UUID, UUID.replace("b3", "c4")]
    )


def test_cleaning_twice_changes_nothing_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = _script("prepare_test_session")
    _databases(tmp_path, monkeypatch)

    module.clean_session_data()

    assert module.clean_session_data() == {
        "test_waste_rows": 0, "history_removed": 0, "history_kept": 0, "lists_retired": 0, "kept_cleared": 0,
    }  # fmt: skip


def _backup_folder(root: Path, name: str, size: int) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "pantry.copy").write_bytes(b"x" * size)


def test_old_backups_are_removed_the_newest_stays_and_the_space_freed_is_reported(tmp_path: Path) -> None:
    module = _script("prepare_test_session")
    tmp_path = tmp_path / "backups"
    for name, size in (("20261216T203407Z", 4000), ("20261221T162312Z", 3000), ("20261228T152454Z", 2000)):
        _backup_folder(tmp_path, name, size)
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "keep.txt").write_text("not a backup folder")

    removed, freed = module.prune_backups(1, tmp_path)

    assert (removed, freed) == (2, 7000)
    kept = sorted(p.name for p in tmp_path.iterdir())
    assert kept == ["20261228T152454Z", "notes"]  # only backups are touched


def test_a_keep_of_zero_still_keeps_the_newest_and_a_missing_folder_is_not_an_error(tmp_path: Path) -> None:
    module = _script("prepare_test_session")
    _backup_folder(tmp_path, "20261228T152454Z", 10)

    assert module.prune_backups(0, tmp_path) == (0, 0)
    assert module.prune_backups(1, tmp_path / "does-not-exist") == (0, 0)


def test_the_plan_guidance_clears_the_keys_the_app_really_uses() -> None:
    module = _script("prepare_test_session")
    source = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "planState.ts").read_text()

    for key in ("mealsight.mealplan.v1", "mealsight.mealplan.active.v1", "mealsight.plans.seen.v1"):
        assert key in module.PLAN_CLEAR_LINE
        assert f"'{key}'" in source, "the console line names a key the app no longer uses"


def test_the_reset_asks_for_the_session_state_unless_the_evaluation_state_is_wanted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    module = _script("prepare_test_session")
    commands: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(module.subprocess, "run", fake_run)

    module.run_reset()
    module.run_reset(session=False)

    assert "--session" in commands[0] and "--session" not in commands[1]


def test_the_default_run_is_the_session_state_and_the_old_behaviour_is_a_flag() -> None:
    module = _script("prepare_test_session")

    assert (
        module.parse_args([]).eval_state is False and module.parse_args(["--eval-state"]).eval_state is True
    )
    assert module.parse_args([]).keep_backups == 1
