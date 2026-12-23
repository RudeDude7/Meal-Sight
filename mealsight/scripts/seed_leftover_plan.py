#!/usr/bin/env python3
"""Builds a 7-day meal plan with a NON-ADJACENT leftover pairing, ready to open in the browser.

A plan lives in the browser (localStorage), not in the app's database, so there is nothing to write to the
server. This asks the running app for the plan (day 1 cooks double, day 3 eats the leftovers, day 2 keeps its
own recipe in between), then prints one line of JavaScript that stores it where the Meal Plan page looks.

Usage:
    python scripts/seed_leftover_plan.py [--api http://localhost:8000] [--timezone America/New_York]
Then, on the Meal Plan page (http://localhost:5173/meal-plan), paste the printed line into the browser's
developer console and reload. The plan page opens on it, as a draft. It changes nothing on the server.
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import sys
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("seed_leftover_plan")
STORAGE_KEY = "mealsight.mealplan.v1"  # lib/planState.ts PLAN_STORAGE_KEY
DAYS = 7
SERVINGS = 2
SOURCE, TARGET = 0, 2  # day 1 cooks double; day 3 eats it; day 2 in between keeps its own recipe


def api_post(base: str, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    parts = urlparse(base)
    conn = http.client.HTTPConnection(parts.hostname or "localhost", parts.port or 80, timeout=180)
    try:
        conn.request("POST", path, body=json.dumps(payload), headers={"Content-Type": "application/json"})
        response = conn.getresponse()
        data = response.read()
        if response.status >= 400:
            raise OSError(f"POST {path}: HTTP {response.status} {data[:300]!r}")
        result: dict[str, Any] = json.loads(data)
        return result
    finally:
        conn.close()


def local_timezone() -> str:
    """The machine's IANA zone (from the /etc/localtime link), else UTC."""
    try:
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            return target.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "UTC"


def keep(day: dict[str, Any]) -> dict[str, Any]:
    if day["state"] == "planned":
        return {"state": "locked", "recipe_id": day["recipe_id"], "recipe_name": day["recipe_name"]}
    return {"state": "open"}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stderr)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument(
        "--api", default="http://localhost:8000", help="the running backend (default %(default)s)"
    )
    parser.add_argument("--timezone", default=local_timezone(), help="IANA zone (default: this machine's)")
    args = parser.parse_args()
    base: dict[str, Any] = {
        "days": DAYS,
        "servings": SERVINGS,
        "timezone": args.timezone,
        "allow_partial": True,
    }
    try:
        first = api_post(args.api, "/api/meal-plan", base)
        specs = [keep(day) for day in first["days"]]
        if len(specs) <= TARGET or specs[SOURCE]["state"] != "locked" or specs[TARGET]["state"] != "locked":
            logger.error("The plan has no cooked day 1 and day 3 to pair; nothing was made.")
            return 1
        specs[TARGET] = {"state": "leftover", "source_index": SOURCE}
        plan = api_post(args.api, "/api/meal-plan", {**base, "day_specs": specs})
    except OSError as exc:
        logger.error("Could not reach the app at %s: %s", args.api, exc)
        return 1
    days = plan["days"]
    start = plan["start_date"]
    stored = {
        "version": 1,
        "savedAt": "2000-01-01T00:00:00.000Z",
        "settings": {
            "days": str(DAYS),
            "startDate": start,
            "servings": str(SERVINGS),
            "maxCookTime": "",
            "restrictions": [],
            "avoidText": "",
            "dislikes": [],
        },
        "plan": plan,
        "locks": [],
        "cooked": {},
        "checked": [],
    }
    logger.info(
        "Day 1 %s (cooks %s servings), day 2 %s, day 3 leftovers of day 1.",
        days[SOURCE]["recipe_name"],
        days[SOURCE]["servings"],
        days[1]["recipe_name"],
    )
    print("Paste this into the browser console on the Meal Plan page, then reload:\n")
    print(f"localStorage.setItem({json.dumps(STORAGE_KEY)}, {json.dumps(json.dumps(stored))})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
