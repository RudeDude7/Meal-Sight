#!/usr/bin/env python3
# ruff: noqa: E501, C408  (a table of choices: long rows, dict(...) rows read better than literals)
"""Builds backend/mealsight/pantry/volume_weights.py: what a measured volume of an ingredient weighs, each row
read from a published source.

NOTHING IS TYPED IN BY HAND. Every gram figure is read from one of two sources by this script, so a number can
always be traced to a row. The King Arthur rows keep the number, the unit and a citation (the chart's row name and
its address), not the chart's phrasing:
  King Arthur  the ingredient weight chart, https://www.kingarthurbaking.com/learn/ingredient-weight-chart
               (saved page; the script reads its table: Ingredient | Volume | Ounces | Grams)
  USDA         FoodData Central, SR Legacy (April 2018 release), food_portion.csv
What this file holds is the CHOICE of which row stands for which ingredient. Those choices are judgments and the
row carries them as a note.

WHEN BOTH SOURCES HAVE THE INGREDIENT (`cross`): if they agree within 10% the row is exact. If they do not, the
row uses USDA (it gives grams to a tenth of a gram where King Arthur rounds to a quarter ounce, which matters for
a teaspoon), is marked TYPICAL, and records the other figure. `typical=True` is also set by hand where the row
stands for something close but not the same (cacao as cocoa, black treacle as molasses, flakes as ground, a
cup of anything cut, grated or sold in pieces): a typical weight is shown as "about" wherever it is used.

Run:  backend/.venv/bin/python3 scripts/build_volume_weights.py <USDA csv dir> <King Arthur page .html>
"""

from __future__ import annotations

import csv
import html
import re
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parent.parent / "backend" / "mealsight" / "pantry" / "volume_weights.py"
KA_URL = "https://www.kingarthurbaking.com/learn/ingredient-weight-chart"
USDA = "USDA FoodData Central, SR Legacy (April 2018)"

ML = {"cup": 236.5882365, "tbsp": 14.78676478125, "tsp": 4.92892159375, "fl oz": 29.5735295625}
_KA_UNITS = {
    "cup": "cup",
    "cups": "cup",
    "tablespoon": "tbsp",
    "tablespoons": "tbsp",
    "teaspoon": "tsp",
    "teaspoons": "tsp",
}


def ka(row: str) -> dict[str, Any]:
    return dict(src="ka", row=row)


def usda(fdc: str, modifier: str, amount: float = 1) -> dict[str, Any]:
    return dict(src="usda", fdc=fdc, modifier=modifier, amount=amount)


# keys: the canonical names a recipe line resolves to (the synonym table does not fold these together, so each
# is named). units: restrict to these recipe units. require/block: words the line must / must not contain.
SPEC: list[dict[str, Any]] = [
    # -- fats and dairy --
    dict(keys=["unsalted butter"], use=ka("Butter"), note="Salted or unsalted weighs the same."),
    dict(keys=["ghee"], use=ka("Ghee")),
    dict(keys=["goose fat"], use=usda("173572", "cup")),
    dict(
        keys=["extra virgin olive oil"],
        use=usda("171413", "cup"),
        note="Olive oil record; the grade does not change the density.",
    ),
    dict(keys=["peanut oil"], use=usda("171410", "cup")),
    dict(keys=["creme fraiche"], use=ka("Crème fraiche")),
    dict(
        keys=["full fat yogurt"],
        use=ka("Yogurt"),
        note="Plain yogurt; a Greek-style one is thicker (left out by name).",
    ),
    dict(keys=["coconut cream"], use=ka("Coconut cream (unsweetened)")),
    dict(
        keys=["semi skimmed milk"],
        use=usda("170870", "cup"),
        note="USDA 2% milk, which is what semi-skimmed is.",
    ),
    dict(keys=["soya milk"], use=usda("172446", "cup")),
    # USDA gives the same 113 g to a shredded cup of each of these, and USDA is public domain.
    dict(
        keys=["cheddar cheese"],
        use=usda("173414", "cup, shredded"),
        typical=True,
        note="Grated; how loosely it is packed changes a cup.",
    ),
    dict(
        keys=["monterey jack cheese"],
        use=usda("170844", "cup, shredded"),
        typical=True,
        note="Grated; how loosely it is packed changes a cup.",
    ),
    dict(
        keys=["mexican cheese"],
        use=usda("173437", "cup, shredded"),
        typical=True,
        note="Queso asadero stands for a Mexican-style melting cheese. Grated; how loosely it is packed changes a cup.",
    ),
    # -- baking --
    dict(keys=["cocoa"], use=ka("Cocoa (unsweetened)"), cross=usda("169593", "cup")),
    dict(
        keys=["cacao"],
        use=ka("Cocoa (unsweetened)"),
        typical=True,
        note="Raw cacao powder read as cocoa powder.",
    ),
    dict(keys=["baking soda"], use=usda("175040", "tsp"), cross=ka("Baking soda")),
    dict(
        keys=["vanilla"],
        use=ka("Vanilla Extract"),
        cross=usda("173471", "tbsp"),
        units=["tsp", "tbsp"],
        note="Spoon measures only: a cup of 'vanilla' is not extract.",
    ),
    dict(
        keys=["chocolate chip"],
        use=usda("169690", "cup chips (6 oz package)"),
        typical=True,
        note="Semisweet chips. Pieces: how they pack changes a cup.",
    ),
    dict(keys=["white chocolate chip"], use=usda("167571", "cup chips"), typical=True, note="Pieces."),
    dict(
        keys=["miniature marshmallow"],
        use=usda("167995", "cup of miniature"),
        cross=ka("Marshmallows (mini)"),
        note="Pieces.",
    ),
    dict(keys=["potato starch"], use=ka("Potato starch")),
    dict(keys=["coco sugar"], use=ka("Coconut sugar")),
    dict(
        keys=["dark brown sugar", "light brown soft sugar"],
        use=usda("168833", "cup packed"),
        cross=ka("Brown sugar (dark or light, packed)"),
        typical=True,
        note="Read as packed, the way recipes mean it.",
    ),
    dict(
        keys=["black treacle"],
        use=ka("Molasses"),
        cross=usda("168820", "cup", 1),
        typical=True,
        note="Treacle is the UK name for a thick molasses; neither chart lists it.",
    ),
    dict(keys=["apricot jam", "raspberry jam"], use=ka("Jam or preserves"), cross=usda("169641", "tbsp")),
    dict(
        keys=["breadcrumb"],
        use=ka("Breadcrumbs (dried)"),
        typical=True,
        note="Dried crumbs; fresh weigh a third as much, and the line does not say.",
    ),
    # -- nuts, seeds, grains, pulses --
    dict(keys=["pine nut"], use=ka("Pine nuts"), cross=usda("170591", "cup"), typical=True),
    dict(keys=["sesame seed"], use=ka("Sesame seeds"), cross=usda("170150", "cup")),
    dict(
        keys=["cashew"],
        use=ka("Cashews (whole)"),
        typical=True,
        note="Whole nuts: the packing changes a cup.",
    ),
    dict(keys=["peanut"], use=ka("Peanuts (whole, shelled)"), cross=usda("172430", "cup"), typical=True),
    dict(
        keys=["basmati rice"],
        use=ka("Rice (long grain, dry)"),
        cross=usda("169756", "cup"),
        typical=True,
        note="Long-grain dry rice standing for basmati.",
    ),
    dict(keys=["brown lentil"], use=usda("172420", "cup"), note="Dry lentils."),
    dict(
        keys=["french lentil", "green red lentil"],
        use=usda("172420", "cup"),
        typical=True,
        note="The same dry-lentil record standing for a named variety.",
    ),
    dict(keys=["bean sprout"], use=usda("169957", "cup"), typical=True, note="Mung bean sprouts."),
    # -- spices and seasonings (the teaspoon is the measure) --
    dict(keys=["cumin seed"], use=usda("170923", "tsp, whole")),
    dict(
        keys=["smoked paprika", "smoky paprika"],
        use=usda("171329", "tsp"),
        typical=True,
        note="Paprika record standing for the smoked kind.",
    ),
    dict(keys=["saffron"], use=usda("170934", "tsp")),
    dict(keys=["turmeric powder"], use=usda("172231", "tsp")),
    dict(keys=["mustard powder"], use=usda("170929", "tsp"), note="Ground mustard seed."),
    dict(
        keys=["coriander seed"],
        use=usda("170922", "tsp"),
        typical=True,
        note="Whole seed; the record does not say whole or ground.",
    ),
    dict(keys=["fennel seed"], use=usda("171323", "tsp, whole")),
    dict(
        keys=["red chilli powder"],
        use=usda("170932", "tsp"),
        typical=True,
        note="Cayenne record standing for red chilli powder.",
    ),
    dict(
        keys=["khu khu"], use=ka("Poppy seeds"), cross=usda("171330", "tbsp"), note="Khus khus is poppy seed."
    ),
    dict(keys=["italian seasoning"], use=ka("Italian Herb Seasoning")),
    dict(
        keys=["ginger"],
        use=usda("170926", "tsp"),
        require=["ground"],
        note="Only where the line says ground; a bare 'ginger' is fresh and is in reference_weights.",
    ),
    dict(
        keys=["chives"],
        use=usda("169994", "tbsp chopped"),
        cross=ka("Chives (fresh)"),
        units=["tbsp", "tsp"],
        note="Fresh chives; the line is a spoon of them chopped.",
    ),
    # -- sauces, condiments, liquids --
    dict(keys=["oyster sauce"], use=usda("174529", "tbsp")),
    dict(keys=["tomato ketchup"], use=usda("168556", "tbsp"), note="USDA calls it catsup."),
    dict(
        keys=["mustard"],
        use=usda("172234", "cup"),
        typical=True,
        note="Prepared yellow mustard standing for whichever prepared mustard the recipe means.",
    ),
    dict(keys=["hot sauce"], use=usda("174527", "tsp"), typical=True, note="Pepper sauce; thickness varies."),
    dict(
        keys=["dark soy sauce"],
        use=usda("174277", "cup"),
        typical=True,
        note="Regular soy sauce standing for dark, which is thicker.",
    ),
    dict(keys=["caper"], use=usda("172238", "tbsp, drained")),
    dict(keys=["cider vinegar"], use=usda("173469", "cup")),
    dict(keys=["balsamic vinegar"], use=usda("172241", "cup")),
    dict(keys=["cooking wine"], use=usda("169070", "tsp")),
    dict(keys=["sake"], use=usda("167723", "fl oz")),
    dict(
        keys=["fish stock"],
        use=usda("171606", "cup"),
        typical=True,
        note="The fish broth record standing for stock.",
    ),
    dict(
        keys=["tomato pur e"],
        use=usda("170460", "cup"),
        note="'Purée' with its accent is read as a different name by the normaliser; the same record as tomato puree.",
    ),
]


def _rows(csv_dir: Path, name: str) -> list[dict[str, str]]:
    with (csv_dir / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _frac(text: str) -> float:
    total = 0.0
    for part in text.split():
        if "/" in part:
            a, b = part.split("/")
            total += float(a) / float(b)
        else:
            total += float(part)
    return total


def _clean(cell: str) -> str:
    text = html.unescape(re.sub("<[^>]+>", "", cell))
    return text.replace(chr(0xAD), "").replace(chr(0xA0), " ").strip()


def load_ka(page: Path) -> dict[str, tuple[float, str, float, str]]:
    """Ingredient -> (amount, unit, grams, the Volume cell as published)."""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", page.read_text(errors="ignore"), flags=re.S)
    out: dict[str, tuple[float, str, float, str]] = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S):
        cells = [_clean(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S)]
        if len(cells) != 4 or cells[0] == "Ingredient":
            continue
        match = re.match(r"^([\d/ ]+?)\s*(cups?|tablespoons?|teaspoons?)\b", cells[1])
        if not match or not re.fullmatch(r"\d+", cells[3]):
            continue
        out[cells[0]] = (_frac(match.group(1)), _KA_UNITS[match.group(2)], float(cells[3]), cells[1])
    return out


def load_usda(csv_dir: Path) -> tuple[dict[str, str], dict[str, list[dict[str, str]]]]:
    foods = {r["fdc_id"]: r["description"] for r in _rows(csv_dir, "food.csv")}
    portions: dict[str, list[dict[str, str]]] = {}
    for r in _rows(csv_dir, "food_portion.csv"):
        portions.setdefault(r["fdc_id"], []).append(r)
    return foods, portions


def resolve(
    spec: dict[str, Any],
    kadata: dict[str, Any],
    foods: dict[str, str],
    portions: dict[str, list[dict[str, str]]],
) -> dict[str, Any]:
    if spec["src"] == "ka":
        amount, unit, grams, _cell = kadata[spec["row"]]
        return dict(
            source=f"King Arthur ingredient weight chart ({KA_URL})",
            ref=spec["row"],
            # The number and the unit, in this project's own words. The chart's cell text ("8 tablespoons (1/2
            # cup)") is its phrasing and is not copied: a measurement is a fact, the wording is the chart's.
            wording=f"{amount:g} {unit} = {grams:g} g",
            unit=unit,
            amount=amount,
            grams=grams,
        )
    hits = [
        p
        for p in portions[spec["fdc"]]
        if spec["modifier"] in (p["modifier"].strip(), p["portion_description"].strip())
        and float(p["amount"]) == spec["amount"]
    ]
    if len(hits) != 1:
        raise SystemExit(
            f"fdc {spec['fdc']} {spec['modifier']!r} x{spec['amount']}: {len(hits)} portions match"
        )
    p = hits[0]
    word = spec["modifier"]
    unit = next((u for u in ("fl oz", "cup", "tbsp", "tsp") if word == u or word.startswith(u)), None)
    if unit is None:
        raise SystemExit(f"cannot read a unit from {word!r}")
    wording = p["modifier"].strip() or p["portion_description"].strip()
    return dict(
        source=f"{USDA}",
        ref=f"fdc {spec['fdc']}: {foods[spec['fdc']]}",
        wording=f"{p['amount']} {wording} = {float(p['gram_weight']):g} g",
        unit=unit,
        amount=float(p["amount"]),
        grams=float(p["gram_weight"]),
    )


def per_ml(r: dict[str, Any]) -> float:
    return float(r["grams"]) / (float(r["amount"]) * ML[r["unit"]])


def main() -> None:
    csv_dir, page = Path(sys.argv[1]), Path(sys.argv[2])
    kadata = load_ka(page)
    foods, portions = load_usda(csv_dir)
    out: list[str] = []
    seen: dict[str, str] = {}
    for spec in SPEC:
        row = resolve(spec["use"], kadata, foods, portions)
        exact = not spec.get("typical", False)
        note = spec.get("note", "")
        if spec.get("cross"):
            other = resolve(spec["cross"], kadata, foods, portions)
            ratio = per_ml(other) / per_ml(row)
            gap = abs(ratio - 1) * 100
            label = "King Arthur" if other["source"].startswith("King") else "USDA"
            if gap > 10:
                if spec["use"]["src"] == "ka":
                    raise SystemExit(
                        f"{spec['keys']}: sources disagree by {gap:.0f}% but the row uses King Arthur; choose USDA"
                    )
                exact = False
                note = (
                    (note + " " if note else "")
                    + f"{label} gives {other['wording']} ({other['ref']}), {gap:.0f}% apart, so this is a typical weight."
                )
            else:
                note = (
                    note + " " if note else ""
                ) + f"Agrees with {label} within {gap:.0f}% ({other['wording']})."
        for key in spec["keys"]:
            if key in seen:
                raise SystemExit(f"{key} appears twice")
            seen[key] = row["ref"]
            out.append(
                f"    {key!r}: VolumeWeight(source={row['source']!r}, ref={row['ref']!r}, wording={row['wording']!r}, unit={row['unit']!r}, amount={row['amount']!r}, grams={row['grams']!r}, exact={exact!r}, units={tuple(spec.get('units', ()))!r}, require={tuple(spec.get('require', ()))!r}, note={note!r}),"
            )
    header = '''# ruff: noqa: E501
"""GENERATED by scripts/build_volume_weights.py: do not edit by hand.

What a measured volume (a cup, a tablespoon, a teaspoon, a millilitre) of an ingredient weighs, read from the
King Arthur ingredient weight chart or USDA FoodData Central SR Legacy. A King Arthur row keeps the number, the unit and a
citation, not the chart's phrasing; a USDA row keeps USDA's own wording (public domain). Each says where it came from. `exact` is False where the row is a typical weight: pieces and grated or packed things, a record
that stands for something close, or two sources more than 10% apart (the note says which).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VolumeWeight:
    source: str
    ref: str
    wording: str
    unit: str
    amount: float
    grams: float
    exact: bool
    units: tuple[str, ...]
    require: tuple[str, ...]
    note: str


VOLUME_WEIGHTS: dict[str, VolumeWeight] = {
'''
    OUT.write_text(header + "\n".join(out) + "\n}\n")
    print(f"wrote {len(out)} rows to {OUT}")


if __name__ == "__main__":
    main()
