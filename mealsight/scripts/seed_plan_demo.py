#!/usr/bin/env python3
"""Thins the demo pantry so a 7-day meal plan has days the pantry cannot cook.

With the full demo pantry every day of a 7-day plan is cookable, so the things worth looking at in the meal
planner (the "plan only the days I can cook" option, the missing-items list, what swapping or re-rolling
does to them) have nothing to show. This removes the chicken and other meat, the eggs and dairy, and the
common vegetables, which leaves about five of seven days cookable and a shopping list for the rest.

It also trims the limes from 3 to 1. The demo plan uses a lime on two different days, so the second of them
runs out: the plan names what runs out and on which day.

It only deletes pantry rows and trims that one quantity, and it never writes the database behind the app:
  - app running (answers on --api): the rows are deleted through the app's own API, no restart needed.
    The rows removed are saved to a JSON file first.
  - app stopped: the database is backed up (copies verified by SHA-256) and the rows deleted directly.
To go back to the full demo pantry:

    python scripts/prepare_test_session.py --reset

Usage:  python scripts/seed_plan_demo.py [--api http://localhost:8000]
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
BACKUP_ROOT = SCRIPT_DIR / "_test_backups"

# What goes: meat, then eggs and dairy, then the common vegetables (the order only matters for the printout).
EXACT = ({"egg", "cheese", "butter", "milk", "yogurt"}, {"potato", "sweet potato", "carrot", "onion"})
# Each rule as a fixed pair of statements (the same rule as goes() applies to rows read through the API).
RULES = (
    (
        "SELECT name FROM pantry WHERE (name LIKE '%chicken%' OR name LIKE 'meat%')"
        " AND name NOT LIKE '%likely%' AND name NOT LIKE '%look%like%'",
        "DELETE FROM pantry WHERE (name LIKE '%chicken%' OR name LIKE 'meat%')"
        " AND name NOT LIKE '%likely%' AND name NOT LIKE '%look%like%'",
    ),
    (
        "SELECT name FROM pantry WHERE name IN ('egg', 'cheese', 'butter', 'milk', 'yogurt')",
        "DELETE FROM pantry WHERE name IN ('egg', 'cheese', 'butter', 'milk', 'yogurt')",
    ),
    (
        "SELECT name FROM pantry WHERE name IN ('potato', 'sweet potato', 'carrot', 'onion')",
        "DELETE FROM pantry WHERE name IN ('potato', 'sweet potato', 'carrot', 'onion')",
    ),
)


# The one row whose quantity is trimmed (name, new quantity): two days of the demo plan each use one.
TIGHT = ("lime", 1)


def goes(name: str) -> bool:
    """The same rule as RULES, for rows read through the API."""
    lowered = name.lower()
    if "likely" in lowered or re.search(r"look\w*\s+like", lowered):
        return False  # a vision-hedged name ("meat likely pork") is a test fixture, not a meat row to thin
    return "chicken" in lowered or lowered.startswith("meat") or any(lowered in group for group in EXACT)


def api_call(base: str, method: str, path: str, payload: object = None) -> dict[str, object]:
    """One JSON request to the running app (plain http.client: the URL is local and given by the user)."""
    parts = urlparse(base)
    conn = http.client.HTTPConnection(parts.hostname or "localhost", parts.port or 80, timeout=30)
    try:
        body = None if payload is None else json.dumps(payload)
        conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read()
        if response.status >= 400:
            raise OSError(f"{method} {path}: HTTP {response.status} {data[:200]!r}")
        return json.loads(data)  # type: ignore[no-any-return]
    finally:
        conn.close()


def app_answers(api: str) -> bool:
    try:
        api_call(api, "GET", "/health")
    except (OSError, ValueError):
        return False
    return True


def tighten_through_api(api: str, items: list[dict[str, object]]) -> None:
    """Trims TIGHT's quantity through the app, and says what it was."""
    name, quantity = TIGHT
    row = next((r for r in items if str(r["name"]).lower() == name), None)
    if row is None:
        print(f"no '{name}' row in the pantry: the running-out example is not set up.")
        return
    before = row["quantity"]
    if before == quantity:
        return
    api_call(api, "PATCH", f"/api/pantry/{row['id']}", {"quantity": quantity})
    print(f"trimmed {name}: {before} -> {quantity} (put it back with the pantry page, or --reset)")


def seed_through_api(api: str) -> int:
    """Deletes the matching rows through the running app (the only writer of its own database)."""
    items = api_call(api, "GET", "/api/pantry")["items"]
    assert isinstance(items, list)
    doomed = [row for row in items if goes(str(row["name"]))]
    tighten_through_api(api, items)
    if not doomed:
        print("nothing to remove: the pantry already has none of those rows.")
        return 0
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    saved = BACKUP_ROOT / f"plan_seed_rows_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    saved.write_text(json.dumps(doomed, indent=1))
    outcome = api_call(api, "POST", "/api/pantry/delete", {"ids": [row["id"] for row in doomed]})
    print(f"removed {len(doomed)} rows through the app: {', '.join(str(r['name']) for r in doomed)}")
    print(f"outcome: {outcome.get('deleted_count', outcome)}")
    print(f"the rows removed are saved in {saved}")
    return 0


logger = logging.getLogger("seed_plan_demo")


def trim_lime_to_one(conn: sqlite3.Connection) -> None:
    """One lime left. A plain count is set to 1; a lime with a container amount is cut down to one container's
    worth, and the count is then whatever the container rule says (1), never set on its own."""
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    from mealsight.pantry.amounts import settle_amounts

    row = conn.execute(
        "SELECT id, quantity, package_amount, package_unit, remaining_amount FROM pantry WHERE name = 'lime'"
    ).fetchone()
    if row is None or row[1] is None or row[1] <= 1:
        return
    tracked = row[2] is not None
    settled = settle_amounts(
        quantity=1,
        package_amount=row[2],
        package_unit=row[3],
        remaining_amount=min(row[4], row[2]) if tracked else None,
    )
    conn.execute(
        "UPDATE pantry SET quantity = ?, remaining_amount = ? WHERE id = ?",
        (settled.quantity, settled.remaining_amount, row[0]),
    )


def pantry_path() -> Path:
    override = os.environ.get("PANTRY_DB_PATH")
    return Path(override).expanduser().resolve() if override else REPO_ROOT / "data" / "pantry.db"


def app_is_running() -> list[str]:
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, check=True).stdout
    found: list[str] = []
    for line in out.splitlines():
        match = re.match(r"\s*(\d+)\s+(.*)", line)
        if not match or int(match.group(1)) == os.getpid():
            continue
        command = match.group(2)
        if ("uvicorn" in command and "mealsight" in command) or "mealsight.mcp_servers" in command:
            found.append(f"{match.group(1)} {command[:100]}")
    return found


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def back_up(db: Path) -> Path:
    target = BACKUP_ROOT / f"plan_seed_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    target.mkdir(parents=True)
    for suffix in ("", "-wal", "-shm"):
        src = Path(str(db) + suffix)
        if src.exists():
            dst = target / f"pantry{suffix}.copy"
            shutil.copy2(src, dst)
            if sha256(src) != sha256(dst):
                raise SystemExit(f"Backup checksum mismatch for {src}; nothing was changed.")
    return target


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument(
        "--api", default="http://localhost:8000", help="the running backend (default %(default)s)"
    )
    args = parser.parse_args()
    if app_answers(args.api):
        logger.info("The app is running at %s: deleting through its API.", args.api)
        code = seed_through_api(args.api)
        print("\nA 7-day plan should now have about 5 cookable days and a shopping list for the rest.")
        print("Back to the full demo pantry:  python scripts/prepare_test_session.py --reset")
        return code
    running = app_is_running()
    if running:
        logger.error("The app is running but did not answer on %s; stop it first. Still running:", args.api)
        for line in running:
            logger.error("  %s", line)
        return 1
    db = pantry_path()
    if not db.exists():
        logger.error("%s does not exist. Run scripts/reset_demo_pantry.py first.", db)
        return 1
    backup = back_up(db)
    logger.info("Backed up (checksums verified): %s", backup)
    with sqlite3.connect(db, timeout=10) as conn:
        before = conn.execute("SELECT COUNT(*) FROM pantry").fetchone()[0]
        for select, delete in RULES:
            names = [r[0] for r in conn.execute(select)]
            conn.execute(delete)
            print(f"removed {len(names):2d}: {', '.join(names) or '(none)'}")
        trim_lime_to_one(conn)
        after = conn.execute("SELECT COUNT(*) FROM pantry").fetchone()[0]
    print(f"\npantry rows: {before} -> {after}")
    print("A 7-day plan should now have about 5 cookable days and a shopping list for the rest.")
    print("Back to the full demo pantry:  python scripts/prepare_test_session.py --reset")
    print(f"Or restore this exact backup:   cp -p {backup}/pantry.copy {db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
