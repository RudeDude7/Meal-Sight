"""A pinned, offline snapshot of the recipe corpus.

recipes.db is gitignored and its rows come from the live TheMealDB API (seed.recipes_from_mealdb), so a fresh
checkout cannot rebuild the SAME corpus: the API can change, and the live database has had rows corrected
since it was fetched. That matters because the Dimension 3 expectations were derived by hand from these exact
recipes. Continuous integration therefore loads this committed snapshot instead of calling the API.

The snapshot carries a content digest of its own rows. Loading verifies it, so a hand edit or a truncated file
fails loudly instead of silently changing what the tests measure.

Regenerate (only when the corpus is meant to change, and then re-derive the Dimension 3 expectations and
update eval/baseline/baseline.json in the same change):

    uv run python -m mealsight.seed.snapshot export

`resplit` rewrites only each recipe's `steps` (long paragraphs split on sentences); see split_long_step.
`retag` re-derives only each recipe's `dietary_tags` from its ingredients with mealsight.matching.diet
(the same rules that enforce the restriction); `retag-db` does the same to the live recipes.db. Neither
re-fetches anything.
`reparse` / `reparse-db` do the same for measures: each line is re-read from its raw_measure by parse_measure
(and parse_stated_amount) and quantity, unit and stated weight are written back where they differ ("3 tbs" ->
tbsp; "1-1/2 cups" -> 1.5, not 1). A line merged from several ("2 tbs + 1 tbs") keeps its quantity.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from importlib import resources
from pathlib import Path
from typing import Any

from mealsight.db import Database, get_recipe_db, init_database

SNAPSHOT_RESOURCE = ("data", "recipes_snapshot.json")
RECIPE_COLUMNS = (
    "id", "name", "cuisine", "meal_type", "cook_time_minutes", "cook_time_source", "prep_time_minutes",
    "difficulty", "servings_base", "dietary_tags", "ingredients", "steps", "image_url", "source",
    "times_recommended", "average_rating",
)  # fmt: skip


def snapshot_path() -> Path:
    return Path(str(resources.files("mealsight.seed").joinpath(*SNAPSHOT_RESOURCE)))


def digest_rows(rows: list[dict[str, Any]]) -> str:
    blob = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


async def export_snapshot(db: Database, path: Path | None = None) -> int:
    selected = ", ".join(RECIPE_COLUMNS)
    rows = [
        {column: row[column] for column in RECIPE_COLUMNS}
        for row in await db.fetch_all(f"SELECT {selected} FROM recipes ORDER BY id")  # noqa: S608 - fixed names
    ]
    payload = {
        "_meta": {
            "note": "Pinned copy of recipes.db's recipes table. See mealsight/seed/snapshot.py.",
            "count": len(rows),
            "sha256": digest_rows(rows),
        },
        "recipes": rows,
    }
    (path or snapshot_path()).write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
    return len(rows)


async def load_snapshot(db: Database, path: Path | None = None) -> int:
    """Loads the snapshot into an initialized recipes database. Idempotent. Returns the row count."""
    payload = json.loads((path or snapshot_path()).read_text())
    rows: list[dict[str, Any]] = payload["recipes"]
    meta = payload["_meta"]
    if len(rows) != meta["count"] or digest_rows(rows) != meta["sha256"]:
        raise ValueError("recipes_snapshot.json does not match its own recorded digest; refusing to load it.")
    columns = {r["name"] for r in await db.fetch_all("PRAGMA table_info(recipes)")}
    if "cook_time_source" not in columns:
        await db.execute("ALTER TABLE recipes ADD COLUMN cook_time_source TEXT")
    placeholders = ", ".join("?" for _ in RECIPE_COLUMNS)
    insert = f"INSERT OR REPLACE INTO recipes ({', '.join(RECIPE_COLUMNS)}) VALUES ({placeholders})"  # noqa: S608
    for row in rows:
        await db.execute(insert, tuple(row[c] for c in RECIPE_COLUMNS))
    return len(rows)


def dedupe_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Applies merge_duplicate_ingredients to every row of the committed snapshot and rewrites it with a fresh
    digest. A transform of the pinned rows, not a re-fetch: the live API has moved on and the live database
    carries corrections, so refetching would change more than this. Returns the impact."""
    from mealsight.seed.recipe_parsing import merge_duplicate_ingredients

    target = path or snapshot_path()
    payload = json.loads(target.read_text())
    rows: list[dict[str, Any]] = payload["recipes"]
    changed: list[dict[str, Any]] = []
    removed = 0
    for row in rows:
        before = json.loads(row["ingredients"])
        after = merge_duplicate_ingredients(before)
        if len(after) != len(before):
            removed += len(before) - len(after)
            changed.append({"id": row["id"], "name": row["name"], "before": len(before), "after": len(after)})
            row["ingredients"] = json.dumps(after)
    payload["_meta"]["sha256"] = digest_rows(rows)
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
    return {
        "recipes_changed": len(changed),
        "lines_removed": removed,
        "changed": changed,
        "sha256": payload["_meta"]["sha256"],
    }


def resplit_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Applies split_long_step to every step of every row of the committed snapshot and rewrites it with a
    fresh digest. Like dedupe_snapshot this transforms the pinned rows and does not re-fetch. Only `steps`
    changes: cook times, ingredients and tags are left exactly as they were. Returns the impact."""
    from mealsight.seed.recipe_parsing import split_long_step

    target = path or snapshot_path()
    payload = json.loads(target.read_text())
    rows: list[dict[str, Any]] = payload["recipes"]
    changed: list[dict[str, Any]] = []
    for row in rows:
        before = json.loads(row["steps"])
        after = [piece for step in before for piece in split_long_step(step)]
        if after != before:
            changed.append({"id": row["id"], "name": row["name"], "before": len(before), "after": len(after)})
            row["steps"] = json.dumps(after)
    payload["_meta"]["sha256"] = digest_rows(rows)
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
    return {"recipes_changed": len(changed), "changed": changed, "sha256": payload["_meta"]["sha256"]}


def _retag_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Re-derives dietary_tags in place for each row; returns what changed (id, name, tags before/after)."""
    from mealsight.matching.diet import derive_dietary_tags

    changed: list[dict[str, Any]] = []
    for row in rows:
        names = [str(i["name"]) for i in json.loads(row["ingredients"])]
        before = json.loads(row["dietary_tags"] or "[]")
        after = derive_dietary_tags(names)
        if sorted(after) != sorted(before):
            changed.append(
                {
                    "id": row["id"],
                    "name": row["name"].strip(),
                    "removed": sorted(set(before) - set(after)),
                    "added": sorted(set(after) - set(before)),
                }
            )
            row["dietary_tags"] = json.dumps(after)
    return changed


def retag_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Re-derives every recipe's dietary_tags in the committed snapshot and rewrites it with a fresh
    digest. Only `dietary_tags` changes. Returns the impact."""
    target = path or snapshot_path()
    payload = json.loads(target.read_text())
    rows: list[dict[str, Any]] = payload["recipes"]
    changed = _retag_rows(rows)
    payload["_meta"]["sha256"] = digest_rows(rows)
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
    return {"recipes_changed": len(changed), "changed": changed, "sha256": payload["_meta"]["sha256"]}


async def retag_database(db: Database) -> dict[str, Any]:
    """Re-derives dietary_tags in the live recipes table, writing only the rows whose tags change."""
    rows = [dict(r) for r in await db.fetch_all("SELECT id, name, dietary_tags, ingredients FROM recipes")]
    changed = _retag_rows(rows)
    by_id = {r["id"]: r for r in rows}
    for entry in changed:
        await db.execute(
            "UPDATE recipes SET dietary_tags = ? WHERE id = ?",
            (by_id[entry["id"]]["dietary_tags"], entry["id"]),
        )
    return {"recipes_changed": len(changed), "changed": changed}


def _reparse_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Re-reads every line's raw_measure with parse_measure and parse_stated_amount, in place, and writes back
    what differs: quantity, unit and the weight a line states for itself ("2 (460g)" -> stated_amount 460,
    stated_unit g). A line merged from several ("2 tbs + 1 tbs" stored as 3) no longer matches what its raw
    text alone would parse to, so those keep their quantity: only a unit they lack is filled in."""
    from mealsight.seed.recipe_parsing import parse_measure, parse_stated_amount

    changed: list[dict[str, Any]] = []
    for row in rows:
        lines = json.loads(row["ingredients"])
        filled: list[dict[str, Any]] = []
        for line in lines:
            raw = line.get("raw_measure")
            if " + " in (raw or ""):
                if line.get("unit") is None:
                    unit = parse_measure(raw)[1]
                    if unit is not None:
                        line["unit"] = unit
                        filled.append({"ingredient": line["name"], "raw_measure": raw, "unit": unit})
                continue
            quantity, unit = parse_measure(raw)
            stated = parse_stated_amount(raw, quantity, unit)
            now = (quantity, unit, stated[0] if stated else None, stated[1] if stated else None)
            before = (
                line.get("quantity"),
                line.get("unit"),
                line.get("stated_amount"),
                line.get("stated_unit"),
            )
            same_quantity = (before[0] is None) == (now[0] is None) and (
                now[0] is None or abs(float(before[0]) - now[0]) < 1e-3
            )
            if same_quantity and before[1:] == now[1:]:
                continue
            line["quantity"], line["unit"] = quantity, unit
            line.pop("stated_amount", None)
            line.pop("stated_unit", None)
            if stated is not None:
                line["stated_amount"], line["stated_unit"] = stated
            filled.append(
                {
                    "ingredient": line["name"],
                    "raw_measure": raw,
                    "before": f"{before[0]} {before[1]}"
                    + (f" (stated {before[2]:g} {before[3]})" if before[2] else ""),
                    "after": f"{quantity} {unit}"
                    + (f" (stated {stated[0]:g} {stated[1]})" if stated else ""),
                }
            )
        if filled:
            row["ingredients"] = json.dumps(lines)
            changed.append({"id": row["id"], "name": row["name"].strip(), "lines": filled})
    return changed


def reparse_snapshot(path: Path | None = None) -> dict[str, Any]:
    """Fills in the missing units of the committed snapshot and rewrites it with a fresh digest. Only
    `ingredients` changes. Returns the impact."""
    target = path or snapshot_path()
    payload = json.loads(target.read_text())
    rows: list[dict[str, Any]] = payload["recipes"]
    changed = _reparse_rows(rows)
    payload["_meta"]["sha256"] = digest_rows(rows)
    target.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")
    lines = sum(len(entry["lines"]) for entry in changed)
    return {
        "recipes_changed": len(changed),
        "lines_changed": lines,
        "changed": changed,
        "sha256": payload["_meta"]["sha256"],
    }


async def reparse_database(db: Database) -> dict[str, Any]:
    """Fills in the missing units in the live recipes table, writing only the rows that change."""
    rows = [dict(r) for r in await db.fetch_all("SELECT id, name, ingredients FROM recipes")]
    changed = _reparse_rows(rows)
    by_id = {r["id"]: r for r in rows}
    for entry in changed:
        await db.execute(
            "UPDATE recipes SET ingredients = ? WHERE id = ?",
            (by_id[entry["id"]]["ingredients"], entry["id"]),
        )
    lines = sum(len(entry["lines"]) for entry in changed)
    return {"recipes_changed": len(changed), "lines_changed": lines, "changed": changed}


async def _main(action: str) -> int:
    db = get_recipe_db()
    try:
        await init_database(db, db.schema_path)
        if action == "export":
            count = await export_snapshot(db)
            print(f"exported {count} recipes to {snapshot_path()}")
        elif action == "retag-db":
            impact = await retag_database(db)
            print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        elif action == "reparse-db":
            impact = await reparse_database(db)
            print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        else:
            print(f"loaded {await load_snapshot(db)} recipes")
    finally:
        await db.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["export", "load", "dedupe", "resplit", "retag", "retag-db", "reparse", "reparse-db"],
    )
    action = parser.parse_args().action
    if action == "dedupe":
        impact = dedupe_snapshot()
        print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        return 0
    if action == "resplit":
        impact = resplit_snapshot()
        print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        return 0
    if action == "reparse":
        impact = reparse_snapshot()
        print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        return 0
    if action == "retag":
        impact = retag_snapshot()
        print(json.dumps({k: v for k, v in impact.items() if k != "changed"}))
        return 0
    return asyncio.run(_main(action))


if __name__ == "__main__":
    raise SystemExit(main())
