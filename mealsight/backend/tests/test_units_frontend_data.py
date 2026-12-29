"""The web app's unit data is generated from the backend's tables and must not drift from them."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parents[2] / "scripts" / "gen_unit_data.py"


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("gen_unit_data", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_committed_frontend_data_is_what_the_backend_tables_generate() -> None:
    generator = _generator()
    assert generator.TARGET.read_text() == generator.render(), (
        "run: python scripts/gen_unit_data.py (from mealsight/backend)"
    )
