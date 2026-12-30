"""Text that arrives by paste carries characters nobody can see. They are stripped before anything is stored.

STRIPPED rather than refused: what is left is exactly what the person could see, and refusing a paste for
something invisible would give them nothing to fix. What is stripped: control characters (a null byte), the
bidirectional overrides and isolates (a right-to-left override makes "rice" read backwards and one name
look like another), zero-width space, word joiner and the byte-order mark. What stays: the joiners some
scripts need and the left/right marks used in Hebrew and Arabic."""

from __future__ import annotations

from datetime import date

import pytest

from mealsight.db.connection import Database
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import edit_pantry_item
from mealsight.pantry.grocery_edit import add_grocery_item
from mealsight.pantry.models import PantryItemInput
from mealsight.pantry.query import get_pantry
from mealsight.pantry.update import update_pantry
from mealsight.utils.names import clean_name

RLO, LRO, ISOLATE, ZWSP, BOM, NUL, WJ = "‮", "‭", "⁦", "​", "﻿", "\x00", "⁠"
TODAY = date(2026, 12, 12)
_S: dict[str, str] = {}


@pytest.mark.parametrize(
    ("pasted", "kept"),
    [
        (f"ri{RLO}ce", "rice"),
        (f"{LRO}rice", "rice"),
        (f"ri{ISOLATE}ce⁩", "rice"),
        (f"ri{ZWSP}ce", "rice"),
        (f"{BOM}rice", "rice"),
        (f"ri{WJ}ce", "rice"),
        (f"ri{NUL}ce", "rice"),
        ("שלום‏", "שלום‏"),  # a right-to-left mark in Hebrew text is part of it
        ("क्‍ष", "क्‍ष"),  # a joiner some scripts need
    ],
)
def test_what_only_steers_or_hides_is_stripped_and_what_is_text_stays(pasted: str, kept: str) -> None:
    assert clean_name(pasted) == kept


async def test_a_pasted_name_is_stored_and_shown_without_the_override(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name=f"{RLO}brown rice{NUL}", quantity=1, unit="bag", category="grain")],
        pantry_db=pantry_db,
        synonym_map=_S,
        today=TODAY,
    )

    rows = await pantry_db.fetch_all("SELECT name, display_name FROM pantry")
    stored = " ".join(str(v) for row in rows for v in row if v)
    assert RLO not in stored and NUL not in stored


@pytest.mark.parametrize("field", ["unit", "package_amount_unit"])
async def test_a_unit_with_a_null_byte_or_override_is_cleaned_wherever_it_enters(
    pantry_db: Database, field: str
) -> None:
    extra = {"package_amount": 500} if field == "package_amount_unit" else {}
    await confirm_items(
        [ConfirmItem(name="flour", quantity=1, category="grain", **{field: f"g{NUL}{RLO}", **extra})],  # type: ignore[arg-type]
        pantry_db=pantry_db,
        synonym_map=_S,
        today=TODAY,
    )

    row = await pantry_db.fetch_one("SELECT unit, package_unit FROM pantry WHERE name = 'flour'")
    assert row is not None
    assert NUL not in str(row["unit"]) and RLO not in str(row["unit"])
    assert row["package_unit"] in (None, "g")


async def test_a_unit_typed_into_the_edit_form_is_cleaned(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="flour", quantity=1, unit="bag", category="grain")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )
    row = await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'flour'")
    assert row is not None

    await edit_pantry_item(int(row["id"]), {"unit": f"{RLO}{NUL}sack"}, pantry_db=pantry_db, synonym_map=_S)

    after = await pantry_db.fetch_one("SELECT unit FROM pantry WHERE id = ?", (row["id"],))
    assert after is not None and after["unit"] == "sack"


async def test_a_photos_unit_is_cleaned_too(pantry_db: Database) -> None:
    await update_pantry(
        [PantryItemInput(name="milk", quantity=1, unit=f"car{NUL}ton{RLO}", category="dairy")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    row = await pantry_db.fetch_one("SELECT unit FROM pantry WHERE name = 'milk'")
    assert row is not None and row["unit"] == "carton"


async def test_a_grocery_lines_name_and_unit_are_cleaned(pantry_db: Database) -> None:
    saved = await add_grocery_item(f"{RLO}sa{NUL}lt", 2, f"g{NUL}{RLO}", pantry_db=pantry_db, synonym_map=_S)

    line = next(i for s in saved.sections for i in s.items)
    assert line.name == "salt"
    assert [q.unit for q in line.quantities] == ["g"]


async def test_a_unit_that_is_only_invisible_is_no_unit(pantry_db: Database) -> None:
    await confirm_items(
        [ConfirmItem(name="flour", quantity=1, unit=f"{NUL}{RLO}", category="grain")],
        pantry_db=pantry_db,
        synonym_map=_S,
    )

    items = await get_pantry(pantry_db=pantry_db, today=TODAY)
    assert [i.unit for i in items if i.name == "flour"] == [None]
