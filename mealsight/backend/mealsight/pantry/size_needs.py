"""Which pantry rows need a container size before cooking can use them, and how much each one matters.

A row "needs a size" when a recipe line that matches it cannot be taken off (the recipe counts it in cups, the
pantry in bags) and a size WOULD let it come off: the very test the cook's receipt applies (pantry.deduction),
run over the whole recipe corpus. So a row counted the way recipes count it (eggs, tomatoes) never appears,
and
neither does a row no recipe line would draw from. A row counted one by one (6 tomatoes) has no container
size to give, so it never appears either. `recipes_affected` is how many recipes have at least one
such line: the order to set sizes in.

Pure: no database, no network.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from mealsight.matching.specificity import find_full_specificity_match
from mealsight.pantry.deduction import package_draw, size_units_that_would_work, stated_of
from mealsight.pantry.quantity_display import quantity_label
from mealsight.pantry.unit_compat import is_counted, units_comparable


@dataclass(frozen=True)
class SizeNeed:
    id: int
    name: str
    quantity: float
    unit: str | None
    # The quantity as a person says it ("1 bunch"); the page shows this, never its own plural rule.
    quantity_text: str | None
    recipes_affected: int
    # The unit to start the size field in (a bottle in ml, a bag in g), and every unit that would convert.
    size_unit: str
    size_units: list[str]


def sizes_needed(
    pantry_rows: Sequence[Mapping[str, Any]],
    recipes: Iterable[Sequence[Mapping[str, Any]]],
    canonical: Callable[[str], str],
) -> list[SizeNeed]:
    """Rows with no container amount that a recipe line would draw from if they had one, most used first."""
    rows = {canonical(str(r["name"])): r for r in pantry_rows if r.get("name") and r.get("id") is not None}
    names = frozenset(rows)
    affected: dict[str, int] = {}
    units: dict[str, list[str]] = {}
    suggested: dict[str, str] = {}
    for lines in recipes:
        seen: set[str] = set()
        for line in lines:
            quantity = line.get("quantity")
            if not line.get("name") or not isinstance(quantity, int | float):
                continue
            key = canonical(str(line["name"]))
            row_key = key if key in rows else find_full_specificity_match(key, names)
            if row_key is None or row_key in seen:
                continue
            row = rows[row_key]
            if (
                row.get("package_amount") is not None
                or is_counted(row.get("unit"))
                or units_comparable(line.get("unit"), row.get("unit"))
            ):
                continue
            found = size_units_that_would_work(row, float(quantity), dict(line), key, stated_of(line))
            if found is None:
                continue
            seen.add(row_key)
            affected[row_key] = affected.get(row_key, 0) + 1
            suggested.setdefault(row_key, found[0])
            units[row_key] = sorted(set(units.get(row_key, [])) | set(found[1]))
    needs = [
        SizeNeed(
            id=int(rows[key]["id"]),
            name=str(rows[key]["name"]),
            quantity=float(rows[key]["quantity"]),
            unit=rows[key].get("unit"),
            quantity_text=quantity_label(float(rows[key]["quantity"]), rows[key].get("unit")),
            recipes_affected=count,
            size_unit=suggested[key] if suggested[key] in units[key] else units[key][0],
            size_units=units[key],
        )
        for key, count in affected.items()
    ]
    return sorted(needs, key=lambda n: (-n.recipes_affected, n.name))


@dataclass(frozen=True)
class SizeUnitFit:
    """How well a container size in g, and one in ml, would let a pantry row be drawn from by the recipes."""

    # Recipe lines that name this ingredient with an amount (the lines a size would be asked to cover).
    lines: int
    # For each unit, how many of those lines it converts, and the recipe units of the ones it does not.
    works: dict[str, int]
    cannot: dict[str, list[str]]


def size_unit_fit(
    row: Mapping[str, Any],
    recipes: Iterable[Sequence[Mapping[str, Any]]],
    canonical: Callable[[str], str],
) -> SizeUnitFit:
    """For one pantry row, which container units (g, ml) the recipe corpus can be drawn in: the same test the
    cook and the bulk list apply (pantry.deduction.package_draw), run for both units over every line that
    would draw from this row. No new rule: it only asks the existing one for each unit, not the one chosen."""
    key = canonical(str(row.get("name") or ""))
    lines = 0
    works = {"g": 0, "ml": 0}
    cannot: dict[str, set[str]] = {"g": set(), "ml": set()}
    for recipe in recipes:
        for line in recipe:
            quantity = line.get("quantity")
            if not line.get("name") or not isinstance(quantity, int | float):
                continue
            line_key = canonical(str(line["name"]))
            if line_key != key and find_full_specificity_match(line_key, frozenset({key})) is None:
                continue
            lines += 1
            text = f"{line['name']} {line.get('raw_measure') or ''}"
            for unit in ("g", "ml"):
                draw = package_draw(
                    float(quantity), line.get("unit"), line_key, unit, text=text, stated=stated_of(line)
                )
                if draw is None:
                    cannot[unit].add(str(line.get("unit") or "count"))
                else:
                    works[unit] += 1
    return SizeUnitFit(lines=lines, works=works, cannot={u: sorted(v) for u, v in cannot.items()})
