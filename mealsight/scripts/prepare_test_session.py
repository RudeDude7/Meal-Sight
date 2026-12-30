#!/usr/bin/env python3
"""Puts the running system into a known state before manual testing, then reports which test-plan
preconditions are satisfied.

It changes data and process state only; it edits no source, config or existing script.

Order of work (see main()):
  1. SAFETY   SIGKILL any uvicorn process serving the app and any mealsight.mcp_servers subprocess, and wait
              until none remain. The databases run in WAL mode, and touching them while a writer holds them
              has corrupted demo data before.
  2. BACKUP   Copy every database (and its -wal/-shm files) to scripts/_test_backups/<utc-timestamp>/ and
              verify each copy by SHA-256. Aborts if any copy differs. Prints the restore command. Then older
              backup folders there are removed (--keep-backups N keeps the N newest, default 1: this one)
              and the space freed is printed.
  3. MODE     --reset (default) runs scripts/reset_demo_pantry.py --session: the pantry a tester wants (the 45
              rows a recipe can draw from carry container sizes; printed expiry dates a day or two away, one
              already past, some unseen for weeks, one unknown quantity, one row of two container sizes) and
              the data around it cleaned: waste-log rows from earlier TEST runs, eval and throwaway traces in
              interaction_history (the real UUID-traced ones stay), the active grocery list retired (so
              nothing is already bought or stocked), kept recommendation and dismissals cleared. It creates
              NO row named "TEST ..." and does none of the things a tester is there to do. --eval-state
              loads the evaluation fixture instead (what the baseline hash describes). --check-only skips
              the reset.
  4. REPORT   Queries the databases directly and prints one PASS/FAIL row per precondition.
  5. TOP-UP   With --top-up only: inserts the minimum rows (names prefixed "TEST ") needed for the FAILING
              preconditions, and says what and why. Never invents recipes.
  6. PROVIDERS  Runs `python -m eval.preflight` and reports which modalities would be unavailable.
  7. HASH     Prints the pantry content hash from the project's own helper (eval.runner.pantry_snapshot) and
              compares it with the recorded values.
  8. FINISH   Prints the commands to start the backend and frontend and a one-line summary.

Exit codes: 0 every hard precondition passes and so does every soft one; 1 the recipe corpus is missing or a
database is unreachable (or a safety/backup step failed); 2 only soft preconditions failed.

    python scripts/prepare_test_session.py                 # reset to the test-session state, then report
    python scripts/prepare_test_session.py --eval-state    # reset to the evaluation fixture instead
    python scripts/prepare_test_session.py --check-only    # inspect only
    python scripts/prepare_test_session.py --check-only --top-up
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
BACKEND_DIR = REPO_ROOT / "backend"
DEFAULT_DATA_DIR = REPO_ROOT / "data"
BACKUP_ROOT = SCRIPT_DIR / "_test_backups"
RESET_SCRIPT = SCRIPT_DIR / "reset_demo_pantry.py"

# The container rule lives in the backend package; a row this script inserts is settled by it, not by SQL
# that happens to comply.
sys.path.insert(0, str(BACKEND_DIR))
from mealsight.pantry.amounts import IncoherentAmounts, settle_amounts  # noqa: E402

# The settings' own environment variables win, as they do for the app (mealsight/config/settings.py).
DB_ENV = {
    "pantry": "PANTRY_DB_PATH",
    "recipes": "RECIPES_DB_PATH",
    "user_intelligence": "USER_INTELLIGENCE_DB_PATH",
}

KNOWN_HASH = "f23f3314d453"
EQUIVALENT_HASH = "25a1ce931d91"

TEST_PREFIX = "TEST "
EXPIRING_WITHIN_DAYS = 3
STALE_AFTER_DAYS = 14
MIN_CONTAINER_ROWS = 3
LOW_FULLNESS = 0.15
MIN_LOGGED_MEALS = 5
KILL_TIMEOUT_SECONDS = 10.0
PREFLIGHT_TIMEOUT_SECONDS = 120

EXIT_OK = 0
EXIT_HARD_FAIL = 1
EXIT_SOFT_FAIL = 2

logger = logging.getLogger("prepare_test_session")

# Every column a test row sets, named, so the statement is fixed text and the values are bound.
PANTRY_INSERT = (
    "INSERT INTO pantry (name, quantity, unit, category, freshness_status, estimated_shelf_days, added_date,"
    " last_seen_date, source, package_amount, package_unit, remaining_amount, vision_text, vision_uncertain)"
    " VALUES (:name, :quantity, :unit, :category, :freshness_status, :estimated_shelf_days, :added_date,"
    " :last_seen_date, :source, :package_amount, :package_unit, :remaining_amount, :vision_text,"
    " :vision_uncertain)"
)


class HardFailure(Exception):
    """Something that makes a test session impossible: reported and exits 1."""


# ---- 1. safety: stop the writers ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Proc:
    pid: int
    command: str


def _app_processes() -> list[Proc]:
    """uvicorn processes serving this app, and the MCP subprocesses, never this script itself."""
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, check=True).stdout
    found: list[Proc] = []
    for line in out.splitlines():
        match = re.match(r"\s*(\d+)\s+(.*)", line)
        if not match:
            continue
        pid, command = int(match.group(1)), match.group(2)
        if pid == os.getpid() or "prepare_test_session" in command:
            continue
        serves_app = "uvicorn" in command and "mealsight" in command
        is_mcp = "mealsight.mcp_servers" in command
        if serves_app or is_mcp:
            found.append(Proc(pid, command))
    return found


def stop_writers() -> list[Proc]:
    """SIGKILLs the writers and waits until none remain. Raises HardFailure if any survive."""
    victims = _app_processes()
    if not victims:
        logger.info("No uvicorn or MCP subprocess is running: nothing to stop.")
        return []
    for proc in victims:
        logger.warning("Killing pid %d: %s", proc.pid, proc.command[:140])
        try:
            os.kill(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            logger.info("pid %d was already gone", proc.pid)
    deadline = time.monotonic() + KILL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if not _app_processes():
            logger.info("All writers stopped (%d killed).", len(victims))
            return victims
        time.sleep(0.25)
    left = _app_processes()
    raise HardFailure(
        f"{len(left)} process(es) survived SIGKILL for {KILL_TIMEOUT_SECONDS:.0f}s: "
        + ", ".join(str(p.pid) for p in left)
        + ". Not touching the databases."
    )


# ---- 2. backup ---------------------------------------------------------------------------------------------


def db_path(name: str) -> Path:
    override = os.environ.get(DB_ENV[name])
    return Path(override).expanduser().resolve() if override else DEFAULT_DATA_DIR / f"{name}.db"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def backup_databases() -> Path:
    """Copies each database with its WAL/SHM files (the WAL can hold committed rows the main file lacks) and
    verifies every copy by checksum. Raises HardFailure on a mismatch."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = BACKUP_ROOT / stamp
    target.mkdir(parents=True, exist_ok=False)
    restores: list[str] = []
    for name in DB_ENV:
        source = db_path(name)
        if not source.exists():
            logger.warning("%s does not exist yet: nothing to back up", source)
            continue
        for suffix in ("", "-wal", "-shm"):
            src = Path(str(source) + suffix)
            if not src.exists():
                continue
            dst = target / f"{name}{suffix}.copy"
            shutil.copy2(src, dst)
            if _sha256(src) != _sha256(dst):
                raise HardFailure(f"Backup checksum mismatch for {src}. Aborting before any change.")
            logger.info("backed up %s (sha256 %s)", src.name, _sha256(dst)[:12])
            restores.append(f"cp -p {shlex.quote(str(dst))} {shlex.quote(str(src))}")
        # A stale WAL left in the data directory must not be replayed over a restored main file.
        for suffix in ("-wal", "-shm"):
            if not (target / f"{name}{suffix}.copy").exists():
                restores.insert(0, f"rm -f {shlex.quote(str(source) + suffix)}")
    logger.info("Backup verified: %s", target)
    print(f"\nBackup: {target}\nRestore (with the app stopped):")
    for line in restores:
        print(f"  {line}")
    return target


# ---- 3. reset ----------------------------------------------------------------------------------------------


def backend_python() -> str:
    venv = BACKEND_DIR / ".venv" / "bin" / "python"
    return str(venv) if venv.exists() else sys.executable


def run_reset(session: bool = True) -> None:
    """Runs the existing reset script (its logic is not reimplemented here), in the test-session state unless
    the evaluation state was asked for."""
    env = {**os.environ, "PYTHONPATH": str(BACKEND_DIR)}
    logger.info("Running %s%s", RESET_SCRIPT.name, " --session" if session else "")
    done = subprocess.run(
        [backend_python(), str(RESET_SCRIPT), *(["--session"] if session else [])],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    for line in (done.stdout + done.stderr).splitlines():
        if line.strip():
            logger.info("reset: %s", line.strip()[:200])
    if done.returncode != 0:
        raise HardFailure(f"{RESET_SCRIPT.name} exited {done.returncode}.")


# ---- 3b. the data around the pantry ----------------------------------------------------------------------

UUID_TRACE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
BACKUP_FOLDER = re.compile(r"^\d{8}T\d{6}Z$")


def clean_session_data() -> dict[str, int]:
    """What a tester must start without, and nothing a tester is there to do.

      * waste_log rows from earlier test runs ("test expired milk", written by --top-up);
      * interaction_history rows that are not real API sessions. A real request is traced by a UUID; the
        evaluation writes "eval-dimension..." traces and a few scripts left "timing-AFTER", "disc", "dfy".
        Real ones stay, so there is a realistic amount of history and none of the exhaust;
      * the ACTIVE grocery list becomes 'replaced' (the row stays): a list already holding a stocked or
        part-bought line means those things have already happened. The tester makes one by confirming a plan;
      * the kept recommendation and the "not now" dismissals.
    Returns what it removed. Writes only through SQL on the files named by the settings' own variables."""
    done = {
        "test_waste_rows": 0,
        "history_removed": 0,
        "history_kept": 0,
        "lists_retired": 0,
        "kept_cleared": 0,
    }
    with sqlite3.connect(db_path("pantry"), timeout=10) as conn:
        done["test_waste_rows"] = conn.execute(
            "DELETE FROM waste_log WHERE lower(item_name) LIKE 'test %'"
        ).rowcount
        done["lists_retired"] = conn.execute(
            "UPDATE grocery_lists SET status = 'replaced' WHERE status = 'active'"
        ).rowcount
        done["kept_cleared"] = conn.execute("DELETE FROM kept_recommendation").rowcount
        conn.execute("DELETE FROM grocery_dismissed")
    with sqlite3.connect(db_path("user_intelligence"), timeout=10) as conn:
        rows = conn.execute("SELECT id, trace_id FROM interaction_history").fetchall()
        doomed = [(row_id,) for row_id, trace in rows if not (trace and UUID_TRACE.match(str(trace)))]
        conn.executemany("DELETE FROM interaction_history WHERE id = ?", doomed)
        done["history_removed"], done["history_kept"] = len(doomed), len(rows) - len(doomed)
    return done


def prune_backups(keep: int = 1, root: Path | None = None) -> tuple[int, int]:
    """Removes all but the `keep` newest backup folders (the one just taken is the newest). Only folders named
    like a backup (<utc-timestamp>) are ever touched. Returns (folders removed, bytes freed)."""
    root = root or BACKUP_ROOT
    if not root.is_dir():
        return 0, 0
    folders = sorted((p for p in root.iterdir() if p.is_dir() and BACKUP_FOLDER.match(p.name)), reverse=True)
    removed = freed = 0
    for folder in folders[max(keep, 1) :]:
        size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
        shutil.rmtree(folder)
        removed, freed = removed + 1, freed + size
    return removed, freed


PLAN_CLEAR_LINE = (
    "['mealsight.mealplan.v1','mealsight.mealplan.active.v1','mealsight.plans.seen.v1']"
    ".forEach(k => localStorage.removeItem(k)); location.reload()"
)


def print_plan_guidance() -> None:
    """The meal plan lives in the browser (localStorage), so no script can seed it, and a plan left over from
    an earlier session describes a pantry and a grocery list that no longer exist."""
    lines = [
        "",
        "Meal plan (it lives in your browser, not the database):",
        "  Clear any plan an earlier session left, once, in the browser console on the app's page:",
        f"    {PLAN_CLEAR_LINE}",
        "  Then make one: Meal plan > Plan my week (pick days and servings) > Confirm plan. That is two",
        "  clicks and it creates the grocery list, so it is yours to do: a plan confirmed for you would",
        "  arrive with that list already created. Nothing here seeds a plan, a stocked line, a part-bought",
        "  line or a leftover.",
    ]
    print("\n".join(lines))


# ---- 4. preconditions --------------------------------------------------------------------------------------


@dataclass
class Check:
    name: str
    passed: bool
    actual: str
    needs: str  # what the test plan needs this for
    hard: bool = False


@dataclass
class State:
    recipes: int | None = None
    pantry: list[dict[str, Any]] = field(default_factory=list)
    meals_total: int = 0
    meals_unrated: int = 0
    grocery_lists: int = 0
    problems: list[str] = field(default_factory=list)


def _connect(name: str) -> sqlite3.Connection:
    path = db_path(name)
    if not path.exists():
        raise sqlite3.OperationalError(f"{path} does not exist")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(stamp[:19], fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def read_state() -> State:
    state = State()
    try:
        with _connect("recipes") as conn:
            state.recipes = int(conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0])
    except sqlite3.Error as exc:
        state.problems.append(f"recipes.db unreachable: {exc}")
    try:
        with _connect("pantry") as conn:
            state.pantry = [dict(r) for r in conn.execute("SELECT * FROM pantry")]
            state.grocery_lists = int(conn.execute("SELECT COUNT(*) FROM grocery_lists").fetchone()[0])
    except sqlite3.Error as exc:
        state.problems.append(f"pantry.db unreachable: {exc}")
    try:
        with _connect("user_intelligence") as conn:
            state.meals_total = int(conn.execute("SELECT COUNT(*) FROM meal_history").fetchone()[0])
            state.meals_unrated = int(
                conn.execute("SELECT COUNT(*) FROM meal_history WHERE rating IS NULL").fetchone()[0]
            )
    except sqlite3.Error as exc:
        state.problems.append(f"user_intelligence.db unreachable: {exc}")
    return state


def _days_remaining(row: dict[str, Any], today: datetime) -> int | None:
    """Days to expiry the way the pantry counts it: a typed date, else added date plus the estimated life."""
    expiry = _parse(row.get("expiry_date"))
    if expiry is None:
        added, shelf = _parse(row.get("added_date")), row.get("estimated_shelf_days")
        if added is None or shelf is None:
            return None
        expiry = added + timedelta(days=int(shelf))
    return (expiry.date() - today.date()).days


def _fullness(row: dict[str, Any]) -> float | None:
    size, left = row.get("package_amount"), row.get("remaining_amount")
    if size is None or left is None or size <= 0:
        return None
    return float(left) / (float(size) * max(float(row.get("quantity") or 1), 1.0))


def evaluate(state: State) -> list[Check]:
    today = datetime.now(UTC)
    days = [(_days_remaining(r, today), r) for r in state.pantry]
    expired = sum(1 for d, _ in days if d is not None and d < 0)
    expiring = sum(1 for d, _ in days if d is not None and 0 <= d <= EXPIRING_WITHIN_DAYS)
    stale = 0
    for row in state.pantry:
        seen = _parse(row.get("last_seen_date"))
        if seen is not None and (today - seen).days >= STALE_AFTER_DAYS:
            stale += 1
    containers = [f for f in (_fullness(r) for r in state.pantry) if f is not None]
    low = sum(1 for f in containers if f < LOW_FULLNESS)
    garbled = sum(1 for r in state.pantry if "likely" in str(r.get("name", "")).lower())
    reachable = not state.problems
    corpus = state.recipes or 0
    return [
        Check("recipe corpus seeded", corpus > 0, f"{corpus} recipes", "everything", hard=True),
        Check(
            "databases reachable",
            reachable,
            "all 3 open" if reachable else "; ".join(state.problems),
            "everything",
            hard=True,
        ),
        Check("pantry has rows", len(state.pantry) > 0, f"{len(state.pantry)} rows", "Pantry, matching"),
        Check("an expired item", expired >= 1, f"{expired} expired", "Session 4: Throw out"),
        Check(
            f"an item expiring within {EXPIRING_WITHIN_DAYS} days",
            expiring >= 1,
            f"{expiring} expiring",
            "expiring badge, grocery expiring suggestions",
        ),
        Check(
            f"an item unseen {STALE_AFTER_DAYS}+ days",
            stale >= 1,
            f"{stale} stale",
            "stale ('unsure if still have') badge",
        ),
        Check(
            f"{MIN_CONTAINER_ROWS}+ rows with a container amount",
            len(containers) >= MIN_CONTAINER_ROWS,
            f"{len(containers)} rows",
            "fullness bars",
        ),
        Check(
            f"a container under {LOW_FULLNESS:.0%} full",
            low >= 1,
            f"{low} rows",
            "running-low grocery suggestions",
        ),
        Check("a vision-garbled name ('likely')", garbled >= 1, f"{garbled} rows", "rename path"),
        Check(
            "an unrated logged meal",
            state.meals_unrated >= 1,
            f"{state.meals_unrated} unrated",
            "Session 7: rating",
        ),
        Check(
            f"{MIN_LOGGED_MEALS}+ logged meals",
            state.meals_total >= MIN_LOGGED_MEALS,
            f"{state.meals_total} meals",
            "taste insights threshold",
        ),
        Check(
            "a grocery list row",
            state.grocery_lists >= 1,
            f"{state.grocery_lists} rows",
            "Grocery List page (row count is reported; one is needed to view a list)",
        ),
    ]


def print_table(title: str, checks: list[Check]) -> None:
    width = max(len(c.name) for c in checks)
    print(f"\n{title}")
    print(f"{'precondition'.ljust(width)}  result  actual")
    print(f"{'-' * width}  ------  ------")
    for check in checks:
        mark = "PASS" if check.passed else "FAIL"
        kind = "" if not check.hard else "  (hard)"
        print(f"{check.name.ljust(width)}  {mark}    {check.actual}{kind}")


# ---- 5. top-up ---------------------------------------------------------------------------------------------


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def top_up(state: State, checks: list[Check]) -> list[str]:
    """Inserts the fewest rows that satisfy the failing soft preconditions. Returns what it did, as lines."""
    failing = {c.name: c for c in checks if not c.passed and not c.hard}
    if not failing:
        return []
    now = datetime.now(UTC)
    done: list[str] = []
    pantry_rows: list[tuple[str, dict[str, Any], str]] = []

    def pantry_row(name: str, why: str, **fields: Any) -> None:
        base: dict[str, Any] = {
            "name": f"{TEST_PREFIX}{name}",
            "quantity": 1,
            "unit": "count",
            "category": "other",
            "freshness_status": "fresh",
            "estimated_shelf_days": 30,
            "added_date": _stamp(now),
            "last_seen_date": _stamp(now),
            "source": "manual",
            "package_amount": None,
            "package_unit": None,
            "remaining_amount": None,
            "vision_text": None,
            "vision_uncertain": 0,
        }
        row = {**base, **fields}
        try:
            settled = settle_amounts(
                quantity=row["quantity"],
                package_amount=row["package_amount"],
                package_unit=row["package_unit"],
                remaining_amount=row["remaining_amount"],
            )
        except IncoherentAmounts as exc:
            raise HardFailure(f"The test row {base['name']!r} cannot be stored: {exc}") from exc
        row.update(
            quantity=settled.quantity,
            package_amount=settled.package_amount,
            package_unit=settled.package_unit,
            remaining_amount=settled.remaining_amount,
        )
        pantry_rows.append((base["name"], row, why))

    def has(prefix: str) -> bool:
        return any(name.startswith(prefix) for name in failing)

    if has("an expired item"):
        pantry_row(
            "expired milk",
            "no expired item (Session 4: Throw out)",
            category="dairy",
            unit="carton",
            estimated_shelf_days=7,
            added_date=_stamp(now - timedelta(days=20)),
        )
    if has("an item expiring within"):
        pantry_row(
            "expiring spinach",
            "nothing expiring within 3 days",
            category="vegetable",
            unit="bag",
            estimated_shelf_days=5,
            added_date=_stamp(now - timedelta(days=3)),
        )
    if has("an item unseen"):
        pantry_row(
            "stale rice",
            "nothing unseen for 14+ days",
            category="grain",
            unit="bag",
            estimated_shelf_days=365,
            added_date=_stamp(now - timedelta(days=20)),
            last_seen_date=_stamp(now - timedelta(days=20)),
        )
    containers_needed = 0
    need_container_rows = [n for n in failing if n.endswith("rows with a container amount")]
    if need_container_rows:
        containers_needed = max(0, MIN_CONTAINER_ROWS - _count(checks, "rows with a container amount"))
    low_needed = has("a container under")
    total_containers = max(containers_needed, 1 if low_needed else 0)
    for index in range(total_containers):
        is_low = low_needed and index == 0
        pantry_row(
            f"jar {index + 1}" + (" (nearly empty)" if is_low else ""),
            "fewer than 3 container rows" if not is_low else "no container under 15% full",
            category="condiment",
            unit="jar",
            package_amount=400.0,
            package_unit="g",
            remaining_amount=40.0 if is_low else 300.0,
            estimated_shelf_days=365,
        )
    if has("a vision-garbled name"):
        pantry_row(
            "chicken likely thigh",
            "no vision-garbled name (rename path)",
            category="protein",
            unit="package",
            vision_text="chicken likely thigh",
            vision_uncertain=1,
        )

    meals: list[tuple[str, str | None, str]] = []
    if has("an unrated logged meal"):
        meals.append((f"{TEST_PREFIX}unrated meal", None, "no unrated meal (Session 7: rating)"))
    total_after = state.meals_total + len(meals)
    for index in range(max(0, MIN_LOGGED_MEALS - total_after)):
        meals.append((f"{TEST_PREFIX}logged meal {index + 1}", "4", "fewer than 5 logged meals"))

    with sqlite3.connect(db_path("pantry"), timeout=10) as conn:
        for name, fields, why in pantry_rows:
            conn.execute(PANTRY_INSERT, fields)
            done.append(f"pantry: {name}: {why}")
        if has("a grocery list row"):
            line = {
                "name": f"{TEST_PREFIX}milk",
                "quantities": [],
                "needed_for": [],
                "importance": "important",
                "section": "dairy",
                "is_staple": False,
                "verify_note": None,
                "checked": False,
                "quantity_text": None,
                "manual": True,
            }
            items = json.dumps([{"section": "dairy", "items": [line]}])
            conn.execute("INSERT INTO grocery_lists (status, items) VALUES ('active', ?)", (items,))
            done.append(f"grocery_lists: one list holding '{TEST_PREFIX}milk': no grocery list row")
    if meals:
        with sqlite3.connect(db_path("user_intelligence"), timeout=10) as conn:
            for name, rating, why in meals:
                conn.execute(
                    "INSERT INTO meal_history (recipe_name, cuisine, meal_type, date, rating, servings_made)"
                    " VALUES (?, 'italian', 'dinner', ?, ?, 2)",
                    (name, now.strftime("%Y-%m-%d"), int(rating) if rating else None),
                )
                done.append(f"meal_history: {name}: {why}")
    return done


def _count(checks: list[Check], suffix: str) -> int:
    for check in checks:
        if check.name.endswith(suffix):
            return int(check.actual.split()[0])
    return 0


# ---- 6. providers ------------------------------------------------------------------------------------------

PROVIDER_MODALITIES = {
    "mistral": "text reasoning and photo (vision): no recommendations at all",
    "groq": "voice memos (transcription)",
}


def check_providers() -> list[str]:
    """Runs eval.preflight and returns the lines to print. A provider problem is a warning, never fatal."""
    env = {**os.environ, "PYTHONPATH": str(BACKEND_DIR)}
    try:
        done = subprocess.run(
            [backend_python(), "-m", "eval.preflight"],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=PREFLIGHT_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("Provider preflight did not run: %s", exc)
        return [f"preflight did not run ({type(exc).__name__}): treat every provider as unavailable"]
    text = done.stdout + done.stderr
    lines: list[str] = []
    for provider, loses in PROVIDER_MODALITIES.items():
        answer = re.search(rf"^\s*{provider}: HTTP (\d+)", text, re.MULTILINE)
        verdict = re.search(rf"^\s*-> ({provider}[^\n]*)", text, re.MULTILINE)
        if answer is None or not answer.group(1).startswith("2"):
            code = answer.group(1) if answer else "no answer"
            lines.append(f"{provider}: NOT answering ({code}). Unavailable: {loses}")
            logger.warning("%s is not answering: %s", provider, verdict.group(1) if verdict else code)
        else:
            note = verdict.group(1) if verdict else ""
            limited = "requests/minute" in note
            lines.append(
                f"{provider}: answers (HTTP {answer.group(1)})" + (f". Warning: {note}" if limited else "")
            )
            if limited:
                logger.warning("%s", note)
    return lines


# ---- 7. fixture hash ---------------------------------------------------------------------------------------

_HASH_SNIPPET = (
    "import asyncio, json\n"
    "from eval.runner import pantry_snapshot\n"
    "from mealsight.db import close_all\n"
    "async def main():\n"
    "    try:\n"
    "        return await pantry_snapshot()\n"
    "    finally:\n"
    "        await close_all()  # the database threads would otherwise keep the process alive\n"
    "s = asyncio.run(main())\n"
    "print(json.dumps({k: s.get(k) for k in "
    "('pantry_content_sha256', 'fixture_sha256', 'rows_at_run_start', 'pantry_present')}))\n"
)


def pantry_hash() -> dict[str, Any] | None:
    """The project's own helper (eval.runner.pantry_snapshot), run in the backend's environment."""
    env = {**os.environ, "PYTHONPATH": str(BACKEND_DIR)}
    done = subprocess.run(
        [backend_python(), "-c", _HASH_SNIPPET],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    for line in reversed(done.stdout.splitlines()):
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    logger.warning("The hashing helper gave no result: %s", (done.stderr or done.stdout)[-300:])
    return None


def report_hash() -> None:
    result = pantry_hash()
    print("\nPantry hash (eval.runner.pantry_snapshot, the baseline's own helper):")
    if not result or not result.get("pantry_content_sha256"):
        print("  could not be computed")
        return
    content = str(result["pantry_content_sha256"])
    print(f"  content hash {content}  ({result.get('rows_at_run_start')} rows)")
    print(f"  fixture file hash {result.get('fixture_sha256')}")
    if content == KNOWN_HASH:
        print(f"  MATCHES the baseline's recorded hash {KNOWN_HASH}")
    elif content == EQUIVALENT_HASH:
        print(f"  MATCHES the recorded equivalent {EQUIVALENT_HASH} (not the original {KNOWN_HASH})")
    else:
        print(f"  matches NEITHER {KNOWN_HASH} nor the recorded equivalent {EQUIVALENT_HASH}")
        print("  (expected after --top-up or a changed pantry: the hash covers names, quantities and")
        print("  shelf lives)")


# ---- 8. finish ---------------------------------------------------------------------------------------------


def finish(checks: list[Check]) -> int:
    passed = sum(1 for c in checks if c.passed)
    failed = [c for c in checks if not c.passed]
    print("\nStart the app:")
    backend = shlex.quote(str(BACKEND_DIR))
    serve = "uv run uvicorn mealsight.api.app:app --port 8000 --timeout-graceful-shutdown 15"
    print(f"  backend:  cd {backend} && {serve}")
    print(f"  frontend: cd {shlex.quote(str(REPO_ROOT / 'frontend'))} && npm run dev")
    blocked = "; ".join(f"{c.needs} (needs: {c.name})" for c in failed)
    print(f"\n{passed} of {len(checks)} preconditions pass." + (f" Blocked: {blocked}." if failed else ""))
    if any(c.hard for c in failed):
        return EXIT_HARD_FAIL
    return EXIT_SOFT_FAIL if failed else EXIT_OK


# ---- main --------------------------------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reset", action="store_true", help="reset the pantry to the demo state (default)")
    mode.add_argument("--check-only", action="store_true", help="inspect only; do not reset")
    parser.add_argument(
        "--eval-state",
        action="store_true",
        help="reset to the evaluation fixture (no container sizes, no dates): the state the baseline hash "
        "describes. The default is the test-session state.",
    )
    parser.add_argument(
        "--keep-backups",
        type=int,
        default=1,
        metavar="N",
        help="after taking this run's backup keep the N newest folders in scripts/_test_backups (default 1)",
    )
    parser.add_argument(
        "--top-up",
        action="store_true",
        help="insert the minimum 'TEST ' rows needed for FAILING preconditions (the session state needs "
        "none; this leaves rows named TEST behind)",
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    stop_writers()
    backup_databases()
    removed, freed = prune_backups(args.keep_backups)
    kept = max(args.keep_backups, 1)
    megabytes = freed / 1_000_000
    print(f"Older backups removed: {removed} folder(s), {megabytes:.1f} MB freed (kept the newest {kept}).")
    if not args.check_only:
        run_reset(session=not args.eval_state)
        if not args.eval_state:
            cleaned = clean_session_data()
            print(
                "Session data: "
                f"{cleaned['test_waste_rows']} TEST waste row(s) removed; interaction_history kept "
                f"{cleaned['history_kept']} real, removed {cleaned['history_removed']} eval/throwaway; "
                f"{cleaned['lists_retired']} active grocery list(s) retired; "
                f"{cleaned['kept_cleared']} kept recommendation(s) cleared."
            )
    state = read_state()
    checks = evaluate(state)
    print_table("Preconditions" + (" (after reset)" if not args.check_only else " (check only)"), checks)
    if any(c.hard and not c.passed for c in checks):
        logger.error("Hard precondition failed: the corpus or a database is not usable.")
        print("\nNothing else can proceed until the recipe corpus is seeded (scripts/init_databases.py).")
        return finish(checks)
    if args.top_up:
        inserted = top_up(state, checks)
        print("\nTop-up: " + (f"inserted {len(inserted)} row(s)" if inserted else "nothing to insert"))
        for line in inserted:
            print(f"  + {line}")
        if inserted:
            checks = evaluate(read_state())
            print_table("Preconditions (after top-up)", checks)
    elif any(not c.passed for c in checks):
        print("\nFailing preconditions are left alone (pass --top-up to seed rows prefixed 'TEST ').")
    print("\nProviders (python -m eval.preflight):")
    for line in check_providers():
        print(f"  {line}")
    if args.eval_state or args.check_only:
        report_hash()
    else:
        print("\nPantry hash: not compared. The test-session pantry carries sizes and dates the evaluation")
        print(
            "fixture does not, so its hash differs from the baseline's on purpose (use --eval-state for it)."
        )
    if not args.check_only:
        print_plan_guidance()
    return finish(checks)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stderr)
    args = parse_args(argv)
    try:
        return run(args)
    except HardFailure as exc:
        logger.error("%s", exc)
        return EXIT_HARD_FAIL
    except sqlite3.Error as exc:
        logger.error("A database could not be used: %s", exc)
        return EXIT_HARD_FAIL


if __name__ == "__main__":
    sys.exit(main())
