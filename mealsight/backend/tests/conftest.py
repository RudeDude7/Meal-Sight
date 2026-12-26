"""Suite-wide pytest hooks."""

from __future__ import annotations

import os

import pytest

from tests.corpus import SEED_REASON, recipes_seeded

REQUIRE_CORPUS_ENV = "MEALSIGHT_REQUIRE_CORPUS"


def pytest_sessionstart(session: pytest.Session) -> None:
    """Where the seeded corpus is required (CI), its absence is a failure, not a pile of quiet skips.

    Tests that need the real corpus skip when it is missing, which is right on a laptop with no database.
    In CI that would turn the coverage guards into no-ops that still report green, so CI sets
    MEALSIGHT_REQUIRE_CORPUS=1 and a missing or empty corpus stops the run here, naming what to do.
    """
    if os.environ.get(REQUIRE_CORPUS_ENV) and not recipes_seeded():
        pytest.exit(
            f"{REQUIRE_CORPUS_ENV} is set but the recipe corpus is not seeded ({SEED_REASON}). "
            "Seed it before running the suite; refusing to continue with the corpus tests silently skipped.",
            returncode=2,
        )


@pytest.fixture(autouse=True)
def _forget_rejected_credentials() -> None:
    """A 401 is remembered process-wide so the next call fails fast (providers.credentials). Tests must
    not inherit each other's rejections."""
    from mealsight.providers import credentials

    credentials.reset()
