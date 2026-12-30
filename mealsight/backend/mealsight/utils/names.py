"""What a person types as a NAME (of a food, a grocery line), cleaned at the input boundary.

A name is shown back exactly as typed, so the only things removed are characters that are never part of
one: control characters (a null byte, a bell, an escape), unassigned or private-use code points, and the
invisible characters that exist to change how the text around them is drawn or to hide a difference between
two names: the bidirectional overrides and isolates (a right-to-left override turns "rice" into a name that
reads backwards and can make one name look like another), zero-width space, word joiner and the byte-order
mark. STRIPPED, not refused: a paste that carries one is the person's own text with something invisible in
it, and what remains is what they could see.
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
# Format characters (Cf) that only steer rendering or hide a difference. The joiners some scripts need
# (U+200D, U+200C) and the left/right marks used in Hebrew and Arabic text (U+200E, U+200F) stay.
_INVISIBLE_STEERING = frozenset(
    [
        *(chr(c) for c in range(0x202A, 0x202F)),
        *(chr(c) for c in range(0x2066, 0x206A)),
        "\u200b",
        "\u2060",
        "\ufeff",
    ]
)


def clean_name(value: str) -> str:
    """The name as stored and shown: NFC, no control characters, whitespace collapsed to one space."""
    composed = unicodedata.normalize("NFC", value)
    kept: list[str] = []
    for char in composed:
        if char.isspace():
            kept.append(" ")
        elif char in _INVISIBLE_STEERING:
            continue
        elif unicodedata.category(char) not in _NEVER_IN_A_NAME:
            kept.append(char)
    return " ".join("".join(kept).split())
