"""The search boxes fold accents in the browser (frontend/src/lib/foldAccents.ts) with the same letter map the
match key uses here. Two copies of a list drift; this fails when they do."""

from __future__ import annotations

import re
from pathlib import Path

from mealsight.matching.normalize import ACCENT_LETTER_MAP, fold_accents

FRONTEND_FILE = Path(__file__).resolve().parents[3] / "frontend" / "src" / "lib" / "foldAccents.ts"


def test_the_frontend_letter_map_is_the_backends() -> None:
    text = FRONTEND_FILE.read_text()
    block = text[text.index("ACCENT_LETTER_MAP") : text.index("}", text.index("ACCENT_LETTER_MAP"))]
    found = dict(re.findall(r"^\s*(\S):\s*'([^']*)'", block, flags=re.MULTILINE))
    assert found == ACCENT_LETTER_MAP


def test_the_folds_agree_on_the_words_the_search_exists_for() -> None:
    assert fold_accents("jalapeño") == "jalapeno"
    assert fold_accents("Crème fraîche") == "Creme fraiche"
