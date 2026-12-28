#!/usr/bin/env python3
# ruff: noqa: E501, C408  (a table of choices: long rows, dict(...) rows read better than literals)
"""Builds backend/mealsight/pantry/reference_weights.py from the USDA FoodData Central SR Legacy download.

NOTHING IS TYPED IN BY HAND. Every gram figure in the generated module is read from USDA's food_portion.csv by
this script, together with the portion's own wording, so a number can always be traced to a row. What this file
holds is the CHOICE of which USDA food stands for which ingredient and which portion stands for which kind of
line; those choices are judgments and each carries a note.

Source: USDA FoodData Central, SR Legacy (April 2018 release, published 2019-04-01):
  https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip
Run:  backend/.venv/bin/python3 scripts/build_reference_weights.py /path/to/FoodData_Central_sr_legacy_food_csv_2018-04
Cross-check: the King Arthur ingredient weight chart (https://www.kingarthurbaking.com/learn/ingredient-weight-chart),
recorded on the rows where it disagrees with USDA by more than 10%.

Row kinds:
  each      one whole thing (an onion, an egg) in the sizes USDA gives; a bare count of the ingredient uses it.
  measure   a spoon or cup measure. exact=True: a property of the food (a cup of cornstarch weighs what it weighs),
            used like any density. exact=False: depends on how it is cut or packed (a cup of chopped onion) or the
            two sources disagree: a TYPICAL weight, labelled as one wherever it is shown.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent.parent / "backend" / "mealsight" / "pantry" / "reference_weights.py"
RELEASE = "USDA FoodData Central, SR Legacy (April 2018 release, published 2019-04-01)"

# canonical name -> spec. each: (size label, USDA modifier text, amount). measures: (unit, USDA modifier text,
# amount, exact). units: which recipe units a bare "each" applies to ("" is no unit at all).
# require/block: words that must (any) / must not appear in the line's name and written measure.
SPEC: dict[str, dict[str, Any]] = {
    "onion": dict(
        fdc="170000",
        default="medium",
        each=[("small", "small", 1), ("medium", 'medium (2-1/2" dia)', 1), ("large", "large", 1)],
        units=["", "piece"],
        measures=[("cup", "cup, chopped", 1, False), ("tbsp", "tbsp chopped", 1, False)],
        block=["powder", "flake", "dried", "salt"],
    ),
    "red onion": dict(
        fdc="170000",
        default="medium",
        each=[("small", "small", 1), ("medium", 'medium (2-1/2" dia)', 1), ("large", "large", 1)],
        units=[""],
        measures=[],
        block=["powder", "dried"],
        note="USDA has no separate red onion record; the generic raw onion record is used.",
    ),
    "egg": dict(
        fdc="171287",
        default="large",
        each=[
            ("small", "small", 1),
            ("medium", "medium", 1),
            ("large", "large", 1),
            ("extra large", "extra large", 1),
        ],
        units=[""],
        measures=[],
        block=["flax", "powder", "plant"],
        note="Unstated size is read as large, the size US recipes assume (and the one USDA and King Arthur both list as the standard egg).",
    ),
    "egg yolk": dict(
        fdc="172184",
        default="large",
        each=[("large", "large", 1)],
        units=[""],
        measures=[],
        block=[],
        cross_check="King Arthur lists 1 large egg yolk as 14 g (USDA 17 g).",
    ),
    "garlic": dict(
        fdc="169230",
        default="clove",
        each=[("clove", "clove", 1)],
        units=["clove"],
        bare_count=False,
        measures=[("tsp", "tsp", 1, False)],
        block=["powder", "granule", "salt"],
        note="A bare number beside garlic is not read as cloves; only a written clove, or a spoon measure, is weighed.",
    ),
    "carrot": dict(
        fdc="170393",
        default="medium",
        each=[
            ("small", 'small (5-1/2" long)', 1),
            ("medium", "medium", 1),
            ("large", 'large (7-1/4" to 8-/1/2" long)', 1),
        ],
        units=[""],
        measures=[("cup", "cup chopped", 1, False)],
        block=["baby"],
    ),
    "tomato": dict(
        fdc="170457",
        default="medium",
        each=[
            ("small", 'small whole (2-2/5" dia)', 1),
            ("medium", 'medium whole (2-3/5" dia)', 1),
            ("large", 'large whole (3" dia)', 1),
        ],
        units=[""],
        measures=[("cup", "cup, chopped or sliced", 1, False)],
        block=["tin", "can", "canned", "dried", "sun-dried", "paste", "puree", "sauce"],
    ),
    "potato": dict(
        fdc="170026",
        default="medium",
        each=[
            ("small", 'Potato small (1-3/4" to 2-1/2" dia)', 1),
            ("medium", 'Potato medium (2-1/4" to 3-1/4" dia)', 1),
            ("large", 'Potato large (3" to 4-1/4" dia)', 1),
        ],
        units=[""],
        measures=[("cup", "cup, diced", 0.5, False)],
        block=["sweet", "packet", "mashed", "baby"],
        note="The 'flesh and skin' record: recipes rarely peel and then say so.",
    ),
    "ginger": dict(
        fdc="169231",
        default=None,
        each=[],
        units=[],
        measures=[("tsp", "tsp", 1, False)],
        block=["ground", "dried", "powder"],
    ),
    "tomato puree": dict(
        fdc="170460",
        default=None,
        each=[],
        units=[],
        measures=[("cup", "cup", 1, True)],
        block=[],
        note="Canned puree without salt added: tablespoons and teaspoons follow from the cup.",
    ),
    "green onion": dict(
        fdc="170005",
        default="medium",
        each=[("small", 'small (3" long)', 1), ("medium", 'medium (4-1/8" long)', 1), ("large", "large", 1)],
        units=[""],
        measures=[("cup", "cup, chopped", 1, False), ("tbsp", "tbsp chopped", 1, False)],
        block=[],
    ),
    "parsley": dict(
        fdc="170416",
        default=None,
        each=[],
        units=[],
        measures=[("tbsp", "tbsp", 1, False), ("cup", "cup chopped", 1, False)],
        block=["dried", "dry", "freeze"],
        note="Fresh parsley: a herb's weight by volume depends on how it is packed.",
    ),
    "baking powder": dict(
        fdc="172803",
        default=None,
        each=[],
        units=[],
        measures=[("tsp", "tsp", 1, False)],
        block=[],
        cross_check="King Arthur lists 1 teaspoon as 4 g (USDA 4.6 g, 13% more): the sources disagree, so it is a typical weight.",
    ),
    "cilantro": dict(
        fdc="169997",
        default=None,
        each=[],
        units=[],
        measures=[("cup", "cup", 0.25, False)],
        block=["ground", "seed", "powder"],
        require=["cilantro", "leaves", "chopped", "fresh", "leaf"],
        note="Coriander as leaves only; a bare 'coriander' teaspoon is usually the ground spice and is not weighed.",
    ),
    "red pepper": dict(
        fdc="170108",
        default="medium",
        each=[
            ("small", "small", 1),
            ("medium", 'medium (approx 2-3/4" long, 2-1/2 dia.)', 1),
            ("large", 'large (2-1/4 per pound, approx 3-3/4" long, 3" dia.)', 1),
        ],
        units=[""],
        measures=[],
        block=["flake", "chilli", "chili", "cayenne", "dried", "powder", "paprika"],
    ),
    "yellow pepper": dict(
        fdc="169383",
        default="large",
        each=[("large", 'pepper, large (3-3/4" long, 3" dia)', 1)],
        units=[""],
        measures=[],
        block=["flake", "dried"],
        note="USDA gives only the large pepper; an unstated size is read as that.",
    ),
    "celery": dict(
        fdc="169988",
        default="medium",
        each=[
            ("small", 'stalk, small (5" long)', 1),
            ("medium", 'stalk, medium (7-1/2" - 8" long)', 1),
            ("large", 'stalk, large (11"-12" long)', 1),
        ],
        units=["", "stick"],
        measures=[("cup", "cup chopped", 1, False)],
        block=["seed", "salt", "celeriac"],
    ),
    "chicken breast": dict(
        fdc="171077",
        default="piece",
        each=[("piece", "piece", 1)],
        units=[""],
        measures=[],
        block=["bone-in", "with bone", "thigh"],
        note="USDA's only per-piece figure for a boneless, skinless raw breast.",
    ),
    "lime": dict(
        fdc="168155",
        default="fruit",
        each=[("fruit", 'fruit (2" dia)', 1)],
        units=[""],
        measures=[],
        block=["leaf", "leaves", "kaffir", "juice", "zest", "wedge", "pickle"],
    ),
    "lemon": dict(
        fdc="167746",
        default="fruit",
        each=[("fruit", 'fruit (2-1/8" dia)', 1)],
        units=[""],
        measures=[],
        block=["leaf", "leaves", "juice", "zest", "wedge", "slice", "peel"],
        note="The 'without peel' record: its portion weighs the edible part of a whole lemon.",
    ),
    "bacon": dict(
        fdc="168277",
        default="slice",
        each=[("slice", "slice raw", 1)],
        units=["", "slice"],
        measures=[],
        block=["bit", "cooked"],
    ),
    "leek": dict(
        fdc="169246", default="leek", each=[("leek", "leek", 1)], units=[""], measures=[], block=["freeze"]
    ),
    "bread": dict(
        fdc="167532",
        default="slice",
        each=[("slice", "slice", 1)],
        units=["", "slice"],
        measures=[],
        block=["crumb", "crumbs", "pudding"],
    ),
    "red chilli": dict(
        fdc="170106",
        default="pepper",
        each=[("pepper", "pepper", 1)],
        units=[""],
        measures=[],
        block=["dried", "flake", "powder"],
    ),
    "green chilli": dict(
        fdc="170497",
        default="pepper",
        each=[("pepper", "pepper", 1)],
        units=[""],
        measures=[],
        block=["dried", "flake", "powder"],
    ),
    "zucchini": dict(
        fdc="169291",
        default="medium",
        each=[("small", "small", 1), ("medium", "medium", 1), ("large", "large", 1)],
        units=[""],
        measures=[],
        block=[],
    ),
    "fennel": dict(
        fdc="169385",
        default="bulb",
        each=[("bulb", "bulb", 1)],
        units=["", "piece"],
        measures=[],
        block=["seed"],
    ),
    "cabbage": dict(
        fdc="169975",
        default="medium",
        each=[
            ("small", 'head, small (about 4-1/2" dia)', 1),
            ("medium", 'head, medium (about 5-3/4" dia)', 1),
            ("large", 'head, large (about 7" dia)', 1),
        ],
        units=[""],
        measures=[("cup", "cup, chopped", 1, False)],
        block=["red", "chinese", "savoy"],
        note="A bare 0.25 or 1 beside cabbage is a fraction of a head.",
    ),
    "mushroom": dict(
        fdc="169251",
        default="medium",
        each=[("small", "small", 1), ("medium", "medium", 1), ("large", "large", 1)],
        units=[""],
        measures=[("cup", "cup, pieces or slices", 1, False)],
        block=["dried", "powder"],
    ),
    "cornstarch": dict(
        fdc="169698",
        default=None,
        each=[],
        units=[],
        measures=[("cup", "cup", 1, False)],
        block=[],
        cross_check="King Arthur lists 1/4 cup as 28 g, which is 112 g a cup (USDA 128 g, 14% more): the sources disagree, so it is a typical weight.",
    ),
    "worcestershire sauce": dict(
        fdc="171610", default=None, each=[], units=[], measures=[("tbsp", "tbsp", 1, True)], block=[]
    ),
    "red wine vinegar": dict(
        fdc="172240", default=None, each=[], units=[], measures=[("cup", "cup", 1, True)], block=[]
    ),
    "rapeseed oil": dict(
        fdc="172336",
        default=None,
        each=[],
        units=[],
        measures=[("cup", "cup", 1, True)],
        block=[],
        note="Rapeseed is canola (the UK name for the same crop): USDA's 'Oil, canola' record.",
    ),
    "oregano": dict(
        fdc="171328",
        default=None,
        each=[],
        units=[],
        measures=[("tsp", "tsp, leaves", 1, False)],
        block=["fresh"],
        note="Dried oregano, the form a spoon measure nearly always means; a 'sprig' is not weighed.",
    ),
    "clove": dict(
        fdc="171321",
        default=None,
        each=[],
        units=[],
        measures=[("tsp", "tsp", 1, True)],
        block=["garlic"],
        note="The spice, ground; whole cloves counted one by one are not weighed.",
    ),
    "chicken stock": dict(
        fdc="171562",
        default="cube",
        each=[("cube", "cube", 1)],
        units=[""],
        measures=[],
        block=[],
        require=["cube"],
        note="Only a written stock CUBE is weighed (the corpus folds cubes and litres of stock into one name).",
    ),
}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def main(directory: Path) -> None:
    foods = {r["fdc_id"]: r["description"] for r in _rows(directory / "food.csv")}
    unit_names = {r["id"]: r["name"] for r in _rows(directory / "measure_unit.csv")}
    portions: dict[str, list[dict[str, str]]] = {}
    for r in _rows(directory / "food_portion.csv"):
        portions.setdefault(r["fdc_id"], []).append(r)

    def portion(fdc: str, modifier: str, amount: float) -> dict[str, str]:
        found = [
            p
            for p in portions[fdc]
            if modifier in (p["modifier"], p["portion_description"]) and float(p["amount"]) == amount
        ]
        if len(found) != 1:
            raise SystemExit(f"fdc {fdc}: expected one portion {amount} {modifier!r}, found {len(found)}")
        return found[0]

    def wording(p: dict[str, str]) -> str:
        unit = unit_names.get(p["measure_unit_id"], "")
        unit = "" if unit == "undetermined" else f"{unit} "
        text = p["modifier"] or p["portion_description"]
        return f"{p['amount']} {unit}{text}".strip() + f" = {p['gram_weight']} g"

    rows: list[str] = []
    for name, s in SPEC.items():
        fdc = s["fdc"]
        each = {}
        for label, modifier, amount in s["each"]:
            p = portion(fdc, modifier, amount)
            each[label] = (float(p["gram_weight"]) / amount, wording(p))
        measures = []
        for unit, modifier, amount, exact in s["measures"]:
            p = portion(fdc, modifier, amount)
            measures.append(
                (unit, amount, float(p["gram_weight"]), wording(p), exact and "cross_check" not in s)
            )
        rows.append(
            "    "
            + repr(name)
            + ": ReferenceWeight(\n"
            + f"        fdc_id={fdc!r},\n        food={foods[fdc]!r},\n"
            + f"        default_size={s['default']!r},\n"
            + f"        each={each!r},\n"
            + f"        each_units={tuple(s['units'])!r},\n"
            + f"        bare_count={s.get('bare_count', True)!r},\n"
            + f"        measures={tuple(measures)!r},\n"
            + f"        block={tuple(s['block'])!r},\n"
            + f"        require={tuple(s.get('require', ()))!r},\n"
            + f"        note={s.get('note')!r},\n"
            + f"        cross_check={s.get('cross_check')!r},\n"
            + "    ),"
        )
    header = f'''# ruff: noqa: E501  (generated: long USDA wording and notes)
"""Typical weights for the ingredients recipes most often give by count or by a cup that is not water.

GENERATED by scripts/build_reference_weights.py: do not edit by hand. Every gram figure below was read from
{RELEASE}, file food_portion.csv, together with USDA's own wording of the portion, so each one traces to a
row. The script holds only the choice of which USDA food stands for which ingredient (noted on the row).

An ingredient with no unambiguous USDA record is not in here and is not guessed (see the build script and the
Stage 3 report for the list).
"""

from __future__ import annotations

from dataclasses import dataclass

SOURCE = {RELEASE!r}
SOURCE_URL = "https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip"


@dataclass(frozen=True)
class ReferenceWeight:
    fdc_id: str
    food: str
    default_size: str | None
    # size label -> (grams for one, USDA's wording of the portion)
    each: dict[str, tuple[float, str]]
    # recipe units a bare count applies to ("" is no unit at all)
    each_units: tuple[str, ...]
    bare_count: bool
    # (unit, amount, grams for that amount, USDA's wording, exact): exact is a property of the food; not exact is
    # a typical weight (depends on cutting or packing, or the sources disagree)
    measures: tuple[tuple[str, float, float, str, bool], ...]
    block: tuple[str, ...]
    require: tuple[str, ...]
    note: str | None
    cross_check: str | None


REFERENCE_WEIGHTS: dict[str, ReferenceWeight] = {{
'''
    OUT.write_text(header + "\n".join(rows) + "\n}\n")
    print(f"wrote {len(SPEC)} ingredients to {OUT}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
