"""No second table of unit spellings: what a unit IS is decided in mealsight/units.py alone.

The scan walks every module and flags a list, set, dict or tuple literal that holds two spellings of one unit.
A genuine need goes in ALLOWED with the reason; an entry without a reason fails, and so does a stale one.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from mealsight.units import UNIT_ALIASES, canonical_unit

ROOT = Path(__file__).parents[1] / "mealsight"
# A second table of SPELLINGS is two strings in one literal that name the same unit ("gram" and "g", "tin" and
# "tins", "liter" and "litre"). A set of different units a rule applies to ("can", "packet") or a table
# of what units weigh, keyed by canonical names, is not one and passes without an entry.
CANONICAL = frozenset(c for _, c in UNIT_ALIASES)


def _spellings(strings: list[str]) -> frozenset[str]:
    """The strings that are spellings of one unit that another string in the same literal also spells."""
    groups: dict[str, set[str]] = {}
    for text in strings:
        word = text.lower()
        if len(word) <= 12 and canonical_unit(word) in CANONICAL:
            groups.setdefault(canonical_unit(word), set()).add(word)
    return frozenset(w for spelled in groups.values() if len(spelled) >= 2 for w in spelled)


# (relative path, line of the literal's first element's owner name) -> reason. Keyed by file and the set of
# units found, so moving code around does not break it but a new table does.
ALLOWED: dict[tuple[str, frozenset[str]], str] = {
    ("matching/brand.py", frozenset({"pack", "packet"})): (
        "NOT an alias table. _NON_FOOD_DESCRIPTORS lists words dropped from the END of a product name when "
        "nothing food-like follows them (e.g. 'rice family pack' -> 'rice'), mixed with colours, 'organic' "
        "and 'brand'. 'pack' and 'packet' sit there as separate descriptors, with 'jar', 'bag', 'box'. "
        "Nothing here resolves a spelling to a unit or converts one: adding or removing a unit spelling in "
        "units.py must not change this set, and changing this set must not change any unit."
    ),
    ("seed/recipe_parsing.py", frozenset({"lb", "lbs", "tbs", "tbsp"})): (
        "NOT an alias table. _NON_TERMINAL_WORDS is a sentence-SPLITTING concern: words after which a full "
        "stop is an abbreviation, not the end of a sentence ('Add 2 tbsp. of oil' must not split after "
        "'tbsp.'). It also holds 'approx', 'dr', 'vs', 'e.g' and 'mrs', which are not units. The unit "
        "spellings are in it only because people write them with a full stop; nothing here resolves one to "
        "a canonical unit, and what a unit IS stays in units.py. If this entry is the reason a unit spelling "
        "is missing from units.py, add it there."
    ),
}


def _strings(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Dict):
        elements = [k for k in node.keys if k is not None]
    elif isinstance(node, (ast.List, ast.Set, ast.Tuple)):
        elements = node.elts
    else:
        return []
    return [e.value for e in elements if isinstance(e, ast.Constant) and isinstance(e.value, str)]


def find_tables(root: Path) -> list[tuple[str, int, frozenset[str]]]:
    found: list[tuple[str, int, frozenset[str]]] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel == "units.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            hits = _spellings(_strings(node))
            # Tuples of pairs (alias, canonical) inside a list are caught by the list's own elements below.
            if hits:
                found.append((rel, getattr(node, "lineno", 0), hits))
    return found


def unexplained(
    found: list[tuple[str, int, frozenset[str]]], allowed: dict[tuple[str, frozenset[str]], str]
) -> list[str]:
    problems = [
        f"{rel}:{line} holds a second table of unit spellings {sorted(hits)}; use mealsight.units"
        for rel, line, hits in found
        if (rel, hits) not in allowed
    ]
    problems += [
        f"allowlist entry {key} has no stated reason" for key, why in allowed.items() if not why.strip()
    ]
    seen = {(rel, hits) for rel, _, hits in found}
    problems += [
        f"allowlist entry {key} matches nothing any more; delete it" for key in allowed if key not in seen
    ]
    return problems


def test_there_is_one_table_of_unit_words() -> None:
    assert unexplained(find_tables(ROOT), ALLOWED) == []


def test_a_second_table_planted_in_a_module_is_found(tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text('SIZES = {"gram": 1, "g": 2}\n')
    found = find_tables(tmp_path)
    assert unexplained(found, {}) and "other.py" in unexplained(found, {})[0]


def test_an_allowlist_entry_without_a_reason_fails(tmp_path: Path) -> None:
    (tmp_path / "other.py").write_text('SIZES = {"gram": 1, "g": 2}\n')
    found = find_tables(tmp_path)
    key = ("other.py", found[0][2])
    assert unexplained(found, {key: ""}) == [f"allowlist entry {key} has no stated reason"]
    assert unexplained(found, {key: "weights, not words"}) == []


def test_a_stale_allowlist_entry_fails() -> None:
    assert pytest.approx(0) == 0
    key = ("gone.py", frozenset({"gram", "g"}))
    assert any("matches nothing" in p for p in unexplained([], {key: "reason"}))
