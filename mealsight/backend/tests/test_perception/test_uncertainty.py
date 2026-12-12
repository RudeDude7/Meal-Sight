"""Detecting hedged vision output, and keeping unidentified items apart. Pure; no database, no model."""

from __future__ import annotations

import pytest

from mealsight.utils.vision_uncertainty import (
    analyse_vision_name,
    generic_name,
    number_generic_names,
    signature,
)


@pytest.mark.parametrize(
    "raw",
    [
        "meat likely pork",
        "meat look like ham or pork",
        "packaged meat (possibly ham or pork)",
        "yogurt or similar dairy product",
        "granola or nuts",
        "meat unspecified type",
        "unspecified meat",
    ],
)
def test_hedged_wording_is_uncertain(raw: str) -> None:
    assert analyse_vision_name(raw).uncertain


@pytest.mark.parametrize("raw", ["blueberries", "cucumber", "packaged salad mix", "salt and pepper", "ham"])
def test_plain_names_are_not_uncertain_whatever_confidence_says(raw: str) -> None:
    assert not analyse_vision_name(raw, "medium").uncertain


def test_only_names_that_say_nothing_are_generic() -> None:
    assert analyse_vision_name("meat unspecified type").generic
    assert analyse_vision_name("nut unspecified type").generic
    assert not analyse_vision_name("meat likely pork").generic
    assert not analyse_vision_name("canned food (peaches or similar)").generic
    # "unspecified brand" says which make, not what it is.
    assert not analyse_vision_name("sweetened condensed milk unspecified brand").uncertain


def test_low_confidence_alone_does_not_empty_a_specific_name() -> None:
    result = analyse_vision_name("pork", "low")
    assert result.uncertain and not result.generic


def test_generic_name_is_unidentified_plus_the_noun() -> None:
    assert generic_name(analyse_vision_name("meat unspecified type")) == "unidentified meat"
    assert generic_name(analyse_vision_name("unspecified meat")) == "unidentified meat"


def test_several_unidentified_items_are_numbered_and_one_alone_is_not() -> None:
    assert number_generic_names(["unidentified meat", "unidentified meat", "unidentified nut"], set()) == [
        "unidentified meat 1",
        "unidentified meat 2",
        "unidentified nut",
    ]


def test_numbering_continues_from_what_the_pantry_already_holds() -> None:
    assert number_generic_names(["unidentified meat"], {"unidentified meat"}) == ["unidentified meat 2"]
    assert number_generic_names(["unidentified meat"], {"unidentified meat 1", "unidentified meat 3"}) == [
        "unidentified meat 4"
    ]


def test_signature_ignores_order_hedging_and_packaging_but_not_content() -> None:
    assert signature("packaged meat (looks like beef or pork)") == signature("meat look like pork or beef")
    assert signature("diced ham or meat product") == signature("pre-sliced ham or meat")
    assert signature("meat likely pork") != signature("meat look like ham or pork")
