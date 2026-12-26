"""A name is stored and shown exactly as typed; only the match key is normalised.

Found 2026-12-26: "寿司 crème brûlée עברית" came back as "cr me br l e", and "Sweet Potatoes" as
"sweet potato", because the pantry stored the normalised match key as the item's name. The key is unchanged
(matching must not move); the name as typed now has its own column (pantry.display_name).
"""

from __future__ import annotations

from datetime import date

import pytest

from mealsight.db.connection import Database
from mealsight.matching.normalize import normalize_ingredient
from mealsight.matching.synonyms import resolve_canonical
from mealsight.pantry.capture import ConfirmItem, confirm_items
from mealsight.pantry.edit import PantryEditError, edit_pantry_item
from mealsight.pantry.query import get_pantry
from mealsight.utils.names import clean_name

TODAY = date(2026, 12, 12)


async def _add(db: Database, name: str, **kw: object) -> object:
    return await confirm_items(
        [ConfirmItem(name=name, quantity=1, **kw)], pantry_db=db, synonym_map={}, today=TODAY
    )  # type: ignore[arg-type]


async def _listed(db: Database, key: str) -> tuple[str, str | None]:
    items = await get_pantry(pantry_db=db, today=TODAY)
    item = next(i for i in items if i.name == key)
    return item.name, item.display_name


# ---- the cleaner ----


@pytest.mark.parametrize(
    ("typed", "cleaned"),
    [
        ("crème brûlée", "crème brûlée"),
        ("寿司", "寿司"),
        ("עברית", "עברית"),
        ("寿司 crème brûlée עברית", "寿司 crème brûlée עברית"),
        ("fideuà", "fideuà"),
        ("avocado 🥑", "avocado 🥑"),
        ("bad\x00name", "badname"),
        ("bell\x07ring", "bellring"),
        ("tab\there\nand  more", "tab here and more"),
        ("  spaced   out  ", "spaced out"),
        ("crème", "crème"),  # e + combining grave composes to one character
        ("می‌خواهم", "می‌خواهم"),  # a Persian zero-width non-joiner is part of the word
    ],
)
def test_clean_name_removes_only_what_is_never_part_of_a_name(typed: str, cleaned: str) -> None:
    assert clean_name(typed) == cleaned


# ---- the match key does not move; the name as typed is kept beside it ----


@pytest.mark.parametrize(
    "typed",
    ["Crème Fraîche", "crème brûlée", "fideuà", "Sweet Potatoes", "Fresh Spinach", "寿司 crème brûlée עברית"],
)
async def test_the_match_key_is_exactly_what_it_was_and_the_typed_name_is_kept(
    pantry_db: Database, typed: str
) -> None:
    key = resolve_canonical(normalize_ingredient(typed), {})  # what the matcher has always used

    outcome = (await _add(pantry_db, typed)).outcomes[0]

    assert outcome.stored_name == key
    assert outcome.name == typed  # echoed as typed
    assert await _listed(pantry_db, key) == (key, typed)


async def test_a_name_that_is_its_own_key_stores_no_separate_display_name(pantry_db: Database) -> None:
    await _add(pantry_db, "egg")
    assert await _listed(pantry_db, "egg") == ("egg", None)


async def test_a_null_byte_is_stripped_and_never_echoed_or_stored(pantry_db: Database) -> None:
    outcome = (await _add(pantry_db, "bad\x00name")).outcomes[0]
    assert "\x00" not in outcome.name and outcome.name == "badname"
    rows = await pantry_db.fetch_all("SELECT name, display_name FROM pantry")
    assert all("\x00" not in str(v) for r in rows for v in (r["name"], r["display_name"]) if v)


async def test_adding_more_of_something_keeps_the_name_it_was_first_typed_with(pantry_db: Database) -> None:
    await _add(pantry_db, "Sweet Potatoes")
    await _add(pantry_db, "sweet potato")
    assert await _listed(pantry_db, "sweet potato") == ("sweet potato", "Sweet Potatoes")


async def test_a_rename_keeps_the_new_name_as_typed(pantry_db: Database) -> None:
    await _add(pantry_db, "egg")
    item_id = int((await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'egg'"))["id"])  # type: ignore[index]
    result = await edit_pantry_item(item_id, {"name": "Crème Fraîche"}, pantry_db=pantry_db, synonym_map={})
    assert result.item.name == "cr me fra che" and result.item.display_name == "Crème Fraîche"


async def test_a_null_byte_in_a_rename_is_stripped(pantry_db: Database) -> None:
    await _add(pantry_db, "egg")
    item_id = int((await pantry_db.fetch_one("SELECT id FROM pantry WHERE name = 'egg'"))["id"])  # type: ignore[index]
    result = await edit_pantry_item(item_id, {"name": "ba\x00con"}, pantry_db=pantry_db, synonym_map={})
    assert result.item.name == "bacon" and result.item.display_name is None


# ---- what a name with no Latin letters does (pending a decision on how it should) ----


@pytest.mark.parametrize("typed", ["寿司", "עברית"])
async def test_a_name_with_no_latin_letters_is_refused_with_a_reason_today(
    pantry_db: Database, typed: str
) -> None:
    assert normalize_ingredient(typed) == ""  # nothing to match against
    outcome = (await _add(pantry_db, typed)).outcomes[0]
    assert outcome.status == "failed" and "does not contain an ingredient" in (outcome.error or "")
    assert await pantry_db.fetch_all("SELECT id FROM pantry") == []


async def test_a_non_latin_name_with_an_english_word_stores_intact_and_matches_the_english_word(
    pantry_db: Database,
) -> None:
    await _add(pantry_db, "寿司 (sushi)")
    await _add(pantry_db, "עברית hebrew")
    assert await _listed(pantry_db, "sushi") == ("sushi", "寿司 (sushi)")
    assert await _listed(pantry_db, "hebrew") == ("hebrew", "עברית hebrew")


def test_error_type_is_the_existing_one() -> None:
    assert issubclass(PantryEditError, Exception)
