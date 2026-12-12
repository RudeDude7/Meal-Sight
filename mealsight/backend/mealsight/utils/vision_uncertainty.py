"""Telling when vision was unsure, and naming what it could not identify.

Vision returns a confidence for every item, but it is not a usable signal here. Measured on the 30
benchmark photos it almost never says "low" (see docs/EVALUATION.md), it gave "high" to hedged
answers such as "pre-sliced ham or meat" and "dried beans or lentils", and it gave "medium" to
plain, correct ones ("blueberries"). What the model reliably does when it is unsure is SAY SO IN THE
NAME: "meat likely pork", "meat look like ham or pork", "meat unspecified type", "yogurt or dairy
product". So the hedged phrasing is the signal, and confidence is consulted only as a tiebreaker (a
"low" is believed).

The cleanup this module drives is deliberately small. A hedged name that still says something
specific ("meat likely pork") is kept as vision wrote it: it is honest, readable, and different from
its neighbours. Only a name that says nothing but "I don't know" ("meat unspecified type", "nut
unspecified type", "unspecified meat") is rewritten to "unidentified meat", and those need numbering
when more than one exists, because nothing else tells them apart.

Pure and deterministic; no database, no model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Words that only say "I could not tell". They modify a neighbouring noun and carry no hint of their own.
_MODIFIER_WORDS = frozenset({"unspecified", "unknown", "unidentified", "unclear", "assorted", "indistinct"})
# Words and phrases that introduce a guess or an alternative; what follows them is the hint.
_RELATIONAL = re.compile(
    r"\b(?:likely|possibly|probably|maybe|perhaps|appears?(?: to be)?|seems?(?: to be)?|"
    r"looks? like|some kind of|similar to|or similar|or)\b"
)
# Filler that follows a hedge and says nothing about what the thing is ("unspecified type", "unknown brand").
_FILLER = frozenset(
    {
        "type", "kind", "variety", "brand", "unit", "item", "product", "thing", "top", "bottom", "middle",
        "shelf", "left", "right", "back", "front", "partially", "visible", "a", "an", "the", "of", "or",
    }
)  # fmt: skip

_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class NameAnalysis:
    """What a raw vision name says about vision's own certainty."""

    raw: str
    uncertain: bool
    reasons: tuple[str, ...]
    base: str
    hint: str
    generic: bool


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def analyse_vision_name(raw: str, confidence: str | None = None) -> NameAnalysis:
    """Whether vision hedged this name, why, and whether anything specific is left once the hedging is
        removed.

    `generic` is true only when the name is uncertain AND offers no hint at all ("meat unspecified
        type"): those are the names that cannot be told apart and that no correction could safely be
        remembered for.
    """
    text = " ".join(raw.lower().split())
    # "unspecified brand" says nothing about WHAT the item is, only which make; it is not a hedge.
    text = re.sub(r"\b(?:unspecified|unknown|unclear) (?:brand|make|label)\b", "", text).strip()
    reasons: list[str] = []
    words = _words(text)

    modifiers = [w for w in words if w in _MODIFIER_WORDS]
    if modifiers:
        reasons.append(f"says '{modifiers[0]}'")

    relational = _RELATIONAL.search(text)
    if relational:
        reasons.append(f"hedges with '{relational.group(0)}'")
    elif text.startswith("or ") or text.endswith(" or"):
        reasons.append("an unfinished alternative")
    if confidence == "low":
        reasons.append("low confidence")

    if relational:
        left = [
            w for w in _words(text[: relational.start()]) if w not in _MODIFIER_WORDS and w not in _FILLER
        ]
        right = [w for w in _words(text[relational.end() :]) if w not in _MODIFIER_WORDS and w not in _FILLER]
        base = " ".join(left) or " ".join(right)
        hint = " ".join(right) if left else ""
        if not right:  # "peaches or similar": the left side is itself the guess
            hint = " ".join(left)
    else:
        kept = [w for w in words if w not in _MODIFIER_WORDS and w not in _FILLER]
        base, hint = " ".join(kept), ""

    uncertain = bool(reasons)
    # Low confidence alone doubts a name that is otherwise specific; only worded hedging empties it.
    worded = bool(modifiers) or relational is not None
    return NameAnalysis(
        raw=raw,
        uncertain=uncertain,
        reasons=tuple(reasons),
        base=base,
        hint=hint,
        generic=worded and hint == "",
    )


# Packaging and cut words vision adds or drops from one run to the next; they do not change WHAT the item is.
_PACKAGING = frozenset({"pre", "sliced", "diced", "packaged", "packed", "package", "pack", "pre-sliced"})


def signature(raw: str) -> str:
    """A key for "the same hedged reading": the content words of a phrase, hedging and packaging removed,
        sorted.

    Vision re-words a hedged answer between runs of the same photo ("beef or pork" / "pork or beef" /
        "packaged meat, looks like beef or pork"), so remembering the exact phrase would rarely match
        twice. Equal signatures mean the same words in any order; it is deliberately NOT fuzzy: "meat
        likely pork" and "meat look like ham or pork" stay different readings, because one correction
        must not claim a neighbour's phrase.
    """
    text = _RELATIONAL.sub(" ", " ".join(raw.lower().split()))
    words = {
        w
        for w in _words(text)
        if w not in _MODIFIER_WORDS and w not in _FILLER and w not in _PACKAGING and not w.isdigit()
    }
    return " ".join(sorted(_singular(w) for w in words))


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def generic_name(analysis: NameAnalysis) -> str:
    """The name for an item vision could say nothing specific about: "unidentified meat"."""
    return f"unidentified {analysis.base}".strip() if analysis.base else "unidentified item"


_ORDINAL = re.compile(r"^(?P<stem>.*?)(?: (?P<n>\d+))?$")


def number_generic_names(stems: list[str], existing_names: set[str]) -> list[str]:
    """Distinct names for generic items, so unidentified things can be told apart.

    `stems` are the generic names of a batch, in order ("unidentified meat" twice). One alone, with
        nothing like it already in the pantry, keeps its plain name. Otherwise each gets a number,
        continuing from the highest one already in the pantry (an existing plain name counts as number
        1), so an unidentified item never merges into a different unidentified item.
    """
    taken: dict[str, int] = {}
    for name in existing_names:
        match = _ORDINAL.match(name)
        if match is None:
            continue
        stem = match.group("stem")
        n = int(match.group("n")) if match.group("n") else 1
        taken[stem] = max(taken.get(stem, 0), n)
    counts: dict[str, int] = {}
    for stem in stems:
        counts[stem] = counts.get(stem, 0) + 1
    seen: dict[str, int] = {}
    out: list[str] = []
    for stem in stems:
        if counts[stem] == 1 and stem not in taken:
            out.append(stem)
            continue
        seen[stem] = seen.get(stem, 0) + 1
        start = taken.get(stem, 0)
        out.append(f"{stem} {start + seen[stem]}")
    return out
