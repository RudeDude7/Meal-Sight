#!/usr/bin/env python3
"""Measures what the meal planner's ingredient-overlap term buys: how many fewer distinct ingredients a
plan needs.

The planner can prefer recipes that share ingredients with what is already being bought (the overlap term).
This
schedules the same plan twice, term on and term off, through the real `generate_meal_plan` and the real
recipe
corpus, and compares `total_distinct_ingredients` (how many different things there are to buy). It exists
so the
number quoted in the docs is something a reader can reproduce, not a sentence in a notes file.

SCENARIOS. Pantry states x constraint sets x plan lengths (3 to 7 days), each scheduled twice:
  full      the demo pantry (test_data/demo_pantry.json, no container amounts)
  half      every second row of it
  quarter   every fourth row of it
  expiring  the full pantry with 15 named items due in 1 to 3 days
  (plus any pantry database you add with --extra NAME=PATH, for example a snapshot of your own pantry)
constraints: none, vegetarian, gluten-free, max 30 minutes, vegetarian and max 30 minutes.

It makes NO provider calls and writes nothing outside --workdir: the pantry states are built in a scratch
directory,
the recipe database is copied there, and the user-history database starts empty (so no variety penalty from
earlier
meals). Every date is pinned to SCENARIO_DATE and the clock is pinned for the services it starts.

WHAT IT REPORTS. The mean percentage reduction over scenarios that have something to buy, its standard
error and 95%
confidence interval, the median, how many scenarios the term helped, left unchanged and made worse, the
pooled
(total-weighted) reduction, and the same by pantry state, plan length and constraint set. The scenarios
share one
corpus, one history and one date, so they are not independent: the interval is optimistic. A mean of
percentages
over small bases is noisy (one ingredient against three is -200%), which is why the pooled figure is
printed too.

Run from the backend directory:
    PYTHONPATH=. .venv/bin/python ../scripts/measure_overlap_effect.py [--workdir DIR] [--extra NAME=PATH
    ...]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import shutil
import sqlite3
import statistics as st
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve()
REPO_ROOT = SCRIPT.parent.parent
FIXTURE = REPO_ROOT / "test_data" / "demo_pantry.json"
SCENARIO_DATE = date(2026, 12, 22)
PINNED_NOW = "2026-12-22T16:00:00"
PLAN_DAYS = range(3, 8)
CONSTRAINTS: dict[str, dict[str, Any]] = {
    "none": {},
    "vegetarian": {"dietary_restrictions": ["vegetarian"]},
    "gluten-free": {"dietary_restrictions": ["gluten-free"]},
    "max30": {"max_cook_time_minutes": 30},
    "veg+max30": {"dietary_restrictions": ["vegetarian"], "max_cook_time_minutes": 30},
}
# The 15 items given a date in the "expiring" state, as days after SCENARIO_DATE.
EXPIRING_IN_DAYS = {
    "cabbage": 2,
    "chicken": 2,
    "potato": 2,
    "blueberry": 3,
    "sugar granulated": 3,
    "cream semi skimmed": 2,
    "cream demi ecr me": 2,
    "wheat bread roll": 1,
    "yogurt or cream": 1,
    "meat": 3,
    "olive oil": 3,
    "egg": 3,
    "spaghetti": 1,
    "brown sugar": 1,
    "bay leaf": 1,
}


# ------------------------------------------ building the pantry states (parent process)


def _env_for(state_dir: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PANTRY_DB_PATH": str(state_dir / "pantry.db"),
        "RECIPES_DB_PATH": str(state_dir / "recipes.db"),
        "USER_INTELLIGENCE_DB_PATH": str(state_dir / "user_intelligence.db"),
        "MEALSIGHT_NOW": PINNED_NOW,
        "PYTHONPATH": os.environ.get("PYTHONPATH", "."),
    }


def _backup(src: Path, dst: Path) -> None:
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as source, sqlite3.connect(dst) as target:
        source.backup(target)


def build_states(workdir: Path, recipes_db: Path) -> dict[str, Path]:
    """The four fixture-derived pantry states, each in its own directory with its own recipe copy."""
    full = workdir / "full"
    full.mkdir(parents=True, exist_ok=True)
    _backup(recipes_db, full / "recipes.db")
    subprocess.run(
        [sys.executable, str(SCRIPT), "--load-demo-pantry"], env=_env_for(full), check=True, cwd=Path.cwd()
    )
    added = SCENARIO_DATE.isoformat()
    conn = sqlite3.connect(full / "pantry.db")
    conn.execute("UPDATE pantry SET added_date = ?, last_seen_date = ?", (added, added))
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    ordered = [row[0] for row in conn.execute("SELECT id FROM pantry ORDER BY id")]
    conn.close()
    states = {"full": full}
    keep = {"half": ordered[0::2], "quarter": ordered[3::4]}
    for name, ids in keep.items():
        target = workdir / name
        target.mkdir(exist_ok=True)
        shutil.copy2(full / "recipes.db", target / "recipes.db")
        _backup(full / "pantry.db", target / "pantry.db")
        with sqlite3.connect(target / "pantry.db") as conn:
            marks = ",".join("?" * len(ids))
            conn.execute(f"DELETE FROM pantry WHERE id NOT IN ({marks})", ids)
        states[name] = target
    target = workdir / "expiring"
    target.mkdir(exist_ok=True)
    shutil.copy2(full / "recipes.db", target / "recipes.db")
    _backup(full / "pantry.db", target / "pantry.db")
    with sqlite3.connect(target / "pantry.db") as conn:
        for item, days in EXPIRING_IN_DAYS.items():
            due = (SCENARIO_DATE + timedelta(days=days)).isoformat()
            conn.execute("UPDATE pantry SET expiry_date = ? WHERE name = ?", (due, item))
    states["expiring"] = target
    return states


def add_extra(workdir: Path, name: str, pantry_db: Path, recipes_db: Path) -> Path:
    target = workdir / name
    target.mkdir(exist_ok=True)
    _backup(recipes_db, target / "recipes.db")
    _backup(pantry_db, target / "pantry.db")
    return target


# ------------------------------------------ child modes (own process: settings read env)


async def _load_demo_pantry() -> None:
    from mealsight.db import close_all
    from mealsight.seed.demo_pantry import load_demo_pantry

    await load_demo_pantry(fixture_path=FIXTURE, with_amounts=False)
    await close_all()


async def _measure_state(state: str, out: Path) -> None:
    from mealsight.agent import meal_planner as planner
    from mealsight.agent.mcp_client import MCPClientManager

    rows = []
    async with MCPClientManager() as manager:
        for cname, kwargs in CONSTRAINTS.items():
            for days in PLAN_DAYS:
                sides: dict[bool, dict[str, Any]] = {}
                for overlap in (True, False):
                    try:
                        plan = await planner.generate_meal_plan(
                            days=days,
                            servings=2,
                            today=SCENARIO_DATE,
                            manager=manager,
                            use_overlap_optimization=overlap,
                            allow_partial=True,
                            **kwargs,
                        )
                    except Exception as exc:  # noqa: BLE001 - an unplannable scenario is recorded, not fatal
                        sides[overlap] = {"error": type(exc).__name__}
                        continue
                    sides[overlap] = {
                        "distinct": plan["total_distinct_ingredients"],
                        "planned": sum(1 for d in plan["days"] if d["state"] == "planned"),
                    }
                rows.append(
                    {
                        "state": state,
                        "constraint": cname,
                        "days": days,
                        "on": sides[True],
                        "off": sides[False],
                    }
                )
    out.write_text(json.dumps(rows))


# ------------------------------------------ the analysis


def _reduction(row: dict[str, dict[str, int]]) -> float:
    return 100 * (row["off"]["distinct"] - row["on"]["distinct"]) / row["off"]["distinct"]


def analyse(rows: list[dict[str, object]]) -> str:
    out: list[str] = []
    ok = [r for r in rows if "error" not in r["on"] and "error" not in r["off"]]  # type: ignore[operator]
    same = [r for r in ok if r["on"]["planned"] == r["off"]["planned"]]  # type: ignore[index]
    measurable = [r for r in same if r["off"]["distinct"] > 0]  # type: ignore[index]
    nothing = len(same) - len(measurable)
    red = [_reduction(r) for r in measurable]  # type: ignore[arg-type]
    n = len(red)
    mean, sd = st.mean(red), st.stdev(red)
    se = sd / math.sqrt(n)
    better = sum(r["on"]["distinct"] < r["off"]["distinct"] for r in measurable)  # type: ignore[index]
    equal = sum(r["on"]["distinct"] == r["off"]["distinct"] for r in measurable)  # type: ignore[index]
    worse = n - better - equal
    on = sum(r["on"]["distinct"] for r in measurable)  # type: ignore[index]
    off = sum(r["off"]["distinct"] for r in measurable)  # type: ignore[index]
    rnd = random.Random(1)
    boot = sorted(st.mean(rnd.choices(red, k=n)) for _ in range(5000))
    out.append(
        f"scenarios: {len(rows)}  planned both ways: {len(same)}  nothing to buy either way: {nothing}"
    )
    out.append(f"measurable: {n}")
    out.append(
        f"mean reduction {mean:.1f}%  sd {sd:.1f}  95% CI [{mean - 1.96 * se:.1f}, {mean + 1.96 * se:.1f}]"
        f"  bootstrap CI [{boot[125]:.1f}, {boot[4874]:.1f}]  median {st.median(red):.1f}%"
        f"  range {min(red):.1f}% to {max(red):.1f}%"
    )
    out.append(f"term helped / unchanged / made worse: {better} / {equal} / {worse}")
    out.append(f"pooled distinct ingredients: on {on}, off {off}: {100 * (off - on) / off:.1f}% fewer")
    for title, key, values in (
        ("by pantry state", "state", sorted({str(r["state"]) for r in rows})),
        ("by plan length", "days", list(PLAN_DAYS)),
        ("by constraint set", "constraint", list(CONSTRAINTS)),
    ):
        out.append(f"{title}:")
        for value in values:
            sub = [_reduction(r) for r in measurable if r[key] == value]  # type: ignore[arg-type]
            if sub:
                out.append(f"  {value!s:14s} n={len(sub):3d}  mean {st.mean(sub):6.1f}%")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--workdir", type=Path, help="scratch directory (default: a new temporary one)")
    parser.add_argument("--recipes-db", type=Path, default=REPO_ROOT / "data" / "recipes.db")
    parser.add_argument("--extra", action="append", default=[], metavar="NAME=PANTRY_DB")
    parser.add_argument("--json-out", type=Path, help="write the per-scenario rows here")
    parser.add_argument("--load-demo-pantry", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure-state", help=argparse.SUPPRESS)
    parser.add_argument("--out", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.load_demo_pantry:
        asyncio.run(_load_demo_pantry())
        return 0
    if args.measure_state:
        asyncio.run(_measure_state(args.measure_state, args.out))
        return 0

    workdir = args.workdir or Path(tempfile.mkdtemp(prefix="mealsight_overlap_"))
    workdir.mkdir(parents=True, exist_ok=True)
    states = build_states(workdir, args.recipes_db)
    for spec in args.extra:
        name, _, path = spec.partition("=")
        states[name] = add_extra(workdir, name, Path(path), args.recipes_db)
    rows: list[dict[str, object]] = []
    for name, directory in states.items():
        out = workdir / f"rows_{name}.json"
        subprocess.run(
            [sys.executable, str(SCRIPT), "--measure-state", name, "--out", str(out)],
            env=_env_for(directory),
            check=True,
            cwd=Path.cwd(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        rows.extend(json.loads(out.read_text()))
        print(f"{name}: done", file=sys.stderr)
    if args.json_out:
        args.json_out.write_text(json.dumps(rows, indent=1))
    print(analyse(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
