#!/usr/bin/env python3
"""Resets the pantry table to the known demo state in test_data/demo_pantry.json,
so every evaluation run (and anyone cloning the repo) starts from identical
pantry conditions. Makes no API calls: the fixture holds the saved vision
output for the demo photos plus two hand-written parts (staples, kitchen_basics).

Procedure (the one adopted after the Phase 8.5 data loss):
  1. refuses to run while uvicorn or any mealsight MCP subprocess is alive
     (a live process can flush stale WAL state over the file),
  2. backs data/pantry.db up to data/backups/ with SQLite's backup API (the file runs in WAL mode, so a plain
     file copy would silently leave out whatever is still in the -wal file) and checks that every table of the
     copy holds the same rows as the original,
  3. empties the pantry table, runs a WAL checkpoint (TRUNCATE) so no stale
     -wal/-shm content survives, then loads the fixture through the real
     update_pantry merge,
  4. prints the resulting row count.

Items seen in several photos are one fridge photographed from several
angles, so they are collapsed to a single entry (largest quantity) rather
than summed. Every row gets added_date = now, so days_remaining equals the
shelf-life estimate and no item starts out expiring or expired.

By default the pantry is loaded WITHOUT the demo container amounts (test_data/demo_pantry_amounts.json) that
the app's own startup adds for the fullness bars, so a scored run sees exactly the pantry its baseline was
measured on. With --session it is loaded the way a TEST SESSION wants it (scripts/prepare_test_session.py
passes this): the 45 rows a recipe can draw from carry container sizes, and apply_session_extras adds
varied freshness, an unknown quantity and a row built from two container sizes. Nothing else is touched.

A pantry prepared for the EVALUATION must be reset with --eval-clock: the evaluation counts freshness from the
date it pins (eval/clock.py), not from the real date, and stamps the rows there. Without the flag the rows are
stamped now and `python -m eval dimension2` refuses to start rather than score a pantry whose days left depend
on when the run began.

Only the pantry table is touched; grocery_lists, consumption_log, waste_log
and user_intelligence.db are left as they are.

Run from the backend directory:
    PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py             # the evaluation state
    PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py --session   # the test-session state
    PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py --eval-clock  # the pinned eval clock
"""

from __future__ import annotations

import argparse
import asyncio
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "test_data" / "demo_pantry.json"
BACKUP_DIR = REPO_ROOT / "data" / "backups"


def _table_rows(path: Path) -> dict[str, list[tuple[object, ...]]]:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {
            name: connection.execute(f"SELECT * FROM {name} ORDER BY 1").fetchall()  # noqa: S608
            for name in names
        }
    finally:
        connection.close()


def _backup(source: Path, target: Path) -> bool:
    """Backs `source` up to `target` through SQLite (reads the -wal too) and checks the copy row for row."""
    original = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    copy = sqlite3.connect(target)
    try:
        original.backup(copy)
    finally:
        copy.close()
        original.close()
    return _table_rows(source) == _table_rows(target)


def _live_processes() -> list[str]:
    found: list[str] = []
    for pattern in ("uvicorn", "mealsight.mcp_servers"):
        try:
            result = subprocess.run(["pgrep", "-fl", pattern], capture_output=True, text=True, check=False)
        except (
            FileNotFoundError
        ):  # a minimal container has no pgrep (and no other processes to guard against)
            continue
        found.extend(line for line in result.stdout.splitlines() if "reset_demo_pantry" not in line)
    return found


async def _reset(session: bool = False) -> int:
    from mealsight.db import close_all

    try:
        return await _reset_inner(session)
    finally:
        await close_all()  # an open connection would keep the process alive after an error


async def _reset_inner(session: bool = False) -> int:
    from mealsight.config.settings import settings
    from mealsight.db import close_all
    from mealsight.seed.demo_pantry import load_demo_pantry

    live = _live_processes()
    if live:
        print("Refusing to reset while these are running (kill them first):", *live, sep="\n  ")
        return 1

    # A fresh checkout (CI, a new clone) has no database files at all. load_demo_pantry applies the
    # schemas and reloads the shelf-life reference (idempotent); the folder has to exist first.
    Path(settings.pantry_db_path).parent.mkdir(parents=True, exist_ok=True)

    db_path = Path(settings.pantry_db_path)
    if db_path.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        backup = BACKUP_DIR / f"pantry.pre_reset_{datetime.now():%Y%m%d_%H%M%S}.db"
        if not _backup(db_path, backup):
            print("The backup does not hold the same rows as the pantry; aborting without changes.")
            return 1
        print(f"Backed up to {backup}")

    added = await load_demo_pantry(fixture_path=FIXTURE, with_amounts=False, session=session)
    print(f"Pantry reset: {added} rows (fixture: {FIXTURE.name}{', test-session state' if session else ''}).")
    await close_all()  # every singleton, including the user database that schema init opened
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Resets the pantry table to the demo state.")
    parser.add_argument(
        "--session",
        action="store_true",
        help="the test-session state: container sizes on the rows that matter, varied freshness, an unknown "
        "quantity and mixed container sizes (the default is the evaluation state)",
    )
    parser.add_argument(
        "--eval-clock",
        action="store_true",
        help="stamp the rows at the evaluation's pinned moment (eval/clock.py) instead of now. The "
        "evaluation counts freshness from that date, so a pantry prepared for it must be stamped this way; "
        "the run refuses a pantry stamped on any other date. Never use it on a pantry a person is using.",
    )
    args = parser.parse_args()
    if args.eval_clock:
        import os

        from eval.clock import PINNED_NOW
        from mealsight.utils.pinned_clock import NOW_OVERRIDE_ENV

        os.environ[NOW_OVERRIDE_ENV] = PINNED_NOW
    code = asyncio.run(_reset(args.session))
    sys.stdout.flush()
    sys.exit(code)
