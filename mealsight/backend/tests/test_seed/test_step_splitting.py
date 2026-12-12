# ruff: noqa: E501  (instruction text is quoted verbatim)
"""Long instruction blocks are split into real steps without splitting inside numbers or asides."""

from __future__ import annotations

import json

from mealsight.seed.recipe_parsing import (
    LONG_STEP_WORDS,
    split_long_step,
    split_paragraphs,
    split_steps,
)
from mealsight.seed.snapshot import digest_rows, snapshot_path

CHAKCHOUKA = (
    "In a large cast iron skillet or sauté pan with a lid, heat oil over medium high heat. Add the onion and "
    "sauté for 2-3 minutes, until softened. Add the peppers and garlic, and sauté for an additional 3-5 "
    "minutes. Add the tomatoes, cumin, paprika, salt, and chili powder. Mix well and bring the mixture to a "
    "simmer. Reduce the heat to medium low and continue to simmer, uncovered, 10-15 minutes until the mixture "
    "has thickened to your desired consistency. (Taste the sauce at this point and adjust for salt and spice, "
    "as desired.) Using the back of a spoon, make four craters in the mixture, large enough to hold an egg. "
    "Crack one egg into each of the craters. Cover the skillet and simmer for 5-7 minutes, until the eggs "
    "have set. Serve immediately with crusty bread or pita."
)


def test_one_block_becomes_one_step_per_action() -> None:
    steps = split_long_step(CHAKCHOUKA)
    assert len(steps) == 10
    assert steps[0].startswith("In a large cast iron skillet") and steps[0].endswith("medium high heat.")
    assert steps[-1] == "Serve immediately with crusty bread or pita."


def test_numbers_ranges_and_temperatures_are_never_split_points() -> None:
    steps = split_long_step(CHAKCHOUKA)
    assert any("2-3 minutes, until softened." in s for s in steps)
    assert any("10-15 minutes until the mixture" in s for s in steps)
    assert not any(s.endswith(("2-3", "10-15", "5-7")) for s in steps)
    text = (
        "Stir 1.5 cups of flour into the warm milk and whisk until completely smooth and free of any lumps at all. "
        "Bake at 180C. Place the tin on the middle shelf and bake for 25 to 30 minutes until golden."
    )
    pieces = split_long_step(text, max_words=10)
    assert any("1.5 cups of flour" in p for p in pieces) and len(pieces) == 2


def test_a_parenthetical_aside_stays_with_the_sentence_before_it() -> None:
    steps = split_long_step(CHAKCHOUKA)
    aside = next(s for s in steps if "(Taste the sauce" in s)
    assert aside.startswith("Reduce the heat to medium low")
    long_aside = (
        "Brown the meat on all sides in a hot pan with a little oil until a deep crust forms on it. "
        "(If it browns too fast, lower the heat. You want a steady sizzle, not a raging sear.) Turn the meat over and rest it."
    )
    pieces = split_long_step(long_aside, max_words=10)
    assert len(pieces) == 2 and "raging sear.)" in pieces[0]


def test_abbreviations_do_not_end_a_sentence_but_mins_does() -> None:
    text = (
        "Whisk 2 tbsp. Sugar into the yolks and keep whisking until the mixture is pale and thick and holds a "
        "ribbon. Cook for 10 mins. Add the onion and fry gently until it is golden brown and soft all through."
    )
    pieces = split_long_step(text, max_words=10)
    assert any("2 tbsp. Sugar" in p for p in pieces)
    assert any(p == "Cook for 10 mins." for p in pieces) or any("Cook for 10 mins." in p for p in pieces)
    assert len(pieces) == 2 or len(pieces) == 3


def test_fragments_join_the_previous_step_and_short_steps_are_untouched() -> None:
    assert split_long_step("Mix well. Enjoy!") == ["Mix well. Enjoy!"]
    text = " ".join(["Fry the onions slowly until they turn a deep golden colour all the way through."] * 5)
    assert len(text.split()) > LONG_STEP_WORDS
    assert split_long_step(text + " Enjoy!")[-1].endswith("Enjoy!")
    assert len(split_long_step(text + " Enjoy!")) == 5


def test_section_numbers_left_by_the_source_are_removed_from_split_pieces() -> None:
    text = (
        "Sear the brisket well on both sides until it is deeply browned all over and set it aside on a plate. "
        "2 Braise the brisket: Return it to the pot with the onions and the stock and cover with a lid tightly."
    )
    assert split_long_step(text, max_words=10)[1].startswith("Braise the brisket:")


def test_paragraph_splitting_still_drives_the_step_count_the_cook_time_uses() -> None:
    raw = CHAKCHOUKA
    assert len(split_paragraphs(raw)) == 1
    assert len(split_steps(raw)) == 10


def test_short_paragraphs_pass_through_exactly() -> None:
    raw = "Preheat the oven.\r\nMix the batter.\r\nBake for 20 minutes."
    assert split_steps(raw) == split_paragraphs(raw)


def test_the_committed_snapshot_has_real_steps_and_a_matching_digest() -> None:
    payload = json.loads(snapshot_path().read_text())
    rows = payload["recipes"]
    assert digest_rows(rows) == payload["_meta"]["sha256"]
    chak = next(r for r in rows if r["name"].strip() == "Chakchouka")
    assert len(json.loads(chak["steps"])) == 10
    long_steps = [s for r in rows for s in json.loads(r["steps"]) if len(s.split()) > 100]
    assert long_steps == [], "no step should still be a 100-word block"
