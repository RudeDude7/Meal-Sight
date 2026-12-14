#!/usr/bin/env python3
"""Resets the pantry table to the known demo state in test_data/demo_pantry.json,
so every evaluation run (and anyone cloning the repo) starts from identical
pantry conditions. Makes no API calls: the fixture holds the saved vision
output for the demo photos plus two hand-written parts (staples, kitchen_basics).

Procedure (the one adopted after the Phase 8.5 data loss):
  1. refuses to run while uvicorn or any mealsight MCP subprocess is alive
     (a live process can flush stale WAL state over the file),
  2. copies data/pantry.db to data/backups/ and checks the MD5 of the copy,
  3. empties the pantry table, runs a WAL checkpoint (TRUNCATE) so no stale
     -wal/-shm content survives, then loads the fixture through the real
     update_pantry merge,
  4. prints the resulting row count.

Items seen in several photos are one fridge photographed from several
angles, so they are collapsed to a single entry (largest quantity) rather
than summed. Every row gets added_date = now, so days_remaining equals the
shelf-life estimate and no item starts out expiring or expired.

The pantry is loaded WITHOUT the demo container amounts (test_data/demo_pantry_amounts.json) that the app's own
startup adds for the fullness bars, so a scored run sees exactly the pantry its baseline was measured on.

Only the pantry table is touched; grocery_lists, consumption_log, waste_log
and user_intelligence.db are left as they are.

Run from the backend directory:
    PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE = REPO_ROOT / "test_data" / "demo_pantry.json"
BACKUP_DIR = REPO_ROOT / "data" / "backups"


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()  # noqa: S324 - integrity check, not security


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


async def _reset() -> int:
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
        shutil.copy2(db_path, backup)
        if _md5(db_path) != _md5(backup):
            print("Backup checksum mismatch; aborting without changes.")
            return 1
        print(f"Backed up to {backup}")

    added = await load_demo_pantry(fixture_path=FIXTURE, with_amounts=False)
    print(f"Pantry reset: {added} rows (fixture: {FIXTURE.name}).")
    await close_all()  # every singleton, including the user database that schema init opened
    return 0


if __name__ == "__main__":
    code = asyncio.run(_reset())
    sys.stdout.flush()
    sys.exit(code)
