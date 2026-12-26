"""What a person types as a NAME (of a food, a grocery line), cleaned at the input boundary.

A name is shown back exactly as typed, so the only things removed are characters that are never part of
one: control characters (a null byte, a bell, an escape) and unassigned or private-use code points.
Whitespace of any kind, including tabs and newlines, becomes a single space. Letters of every script,
accents, emoji and the zero-width joiners some scripts need are left alone. The text is composed to NFC,
so "e" followed by a combining accent and "é" are one name, not two.

This does NOT make a match key: the matcher normalises separately (mealsight.matching.normalize) and that
function is deliberately untouched.
"""

from __future__ import annotations

import unicodedata

# Cc: control (null, bell, escape ...). Cs: lone surrogates. Co: private use. Cn: unassigned.
_NEVER_IN_A_NAME = frozenset({"Cc", "Cs", "Co", "Cn"})


def clean_name(value: str) -> str:
    """The name as stored and shown: NFC, no control characters, whitespace collapsed to one space."""
    composed = unicodedata.normalize("NFC", value)
    kept: list[str] = []
    for char in composed:
        if char.isspace():
            kept.append(" ")
        elif unicodedata.category(char) not in _NEVER_IN_A_NAME:
            kept.append(char)
    return " ".join("".join(kept).split())
