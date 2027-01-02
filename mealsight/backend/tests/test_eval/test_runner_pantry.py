"""The runner records a missing pantry honestly instead of crashing a fresh checkout."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.runner import pantry_snapshot
from mealsight.config.settings import settings
from mealsight.db import close_all


@pytest.fixture
async def _empty_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await close_all()
    monkeypatch.setattr(settings, "pantry_db_path", tmp_path / "data" / "pantry.db")
    yield  # type: ignore[misc]
    await close_all()


@pytest.mark.usefixtures("_empty_data_dir")
async def test_a_missing_pantry_is_recorded_not_raised_and_not_hashed() -> None:
    snap = await pantry_snapshot()
    assert snap["pantry_present"] is False
    assert snap["rows_at_run_start"] is None
    assert snap["pantry_content_sha256"] is None, "never the hash of nothing"
    assert "no such table" in snap["pantry_absent_reason"]
    assert snap["fixture_sha256"], "the fixture description is still recorded"


def test_a_pantry_stamped_on_another_date_is_refused_before_any_model_call() -> None:
    """Dimension 2 reads the seeded pantry, and its days-left are counted from the pinned date. A pantry
    stamped on the real date would make the ranking depend on how long after the reset the run began."""
    from eval.clock import PINNED_NOW
    from eval.runner import EvalSetupError, check_pantry_is_stamped_at_the_pinned_clock

    pinned = PINNED_NOW[:10]
    good = {"pantry_present": True, "stamped_on": {"first": pinned, "last": pinned}}
    check_pantry_is_stamped_at_the_pinned_clock(good)  # the right stamp is accepted
    for bad in (
        {"pantry_present": True, "stamped_on": {"first": "2027-01-01", "last": "2027-01-01"}},
        {"pantry_present": True, "stamped_on": {"first": pinned, "last": "2027-01-01"}},  # mixed
    ):
        with pytest.raises(EvalSetupError, match="--eval-clock"):
            check_pantry_is_stamped_at_the_pinned_clock(bad)
    # an absent pantry is recorded by the snapshot, not refused here
    check_pantry_is_stamped_at_the_pinned_clock({"pantry_present": False})


class _DimensionWasRun(BaseException):
    """Raised if a test that expects a refusal finds the run went on to score a dimension (which would spend
    real model calls). A BaseException so the runner's catch-all cannot turn it into a scorecard."""


def _forbid_dimension_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    import eval.runner as runner

    async def reached(*args: object, **kwargs: object) -> None:
        raise _DimensionWasRun

    for name in (
        "run_dimension1",
        "run_dimension2",
        "run_dimension3",
        "run_dimension4",
        "run_dimension4_mechanics",
    ):
        monkeypatch.setattr(runner, name, reached)


async def test_the_run_itself_refuses_a_wrongly_stamped_pantry_for_dimension_2(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import eval.runner as runner
    from eval.runner import EvalSetupError
    from mealsight.utils.pinned_clock import NOW_OVERRIDE_ENV

    async def wrong_stamp() -> dict[str, object]:
        return {"pantry_present": True, "stamped_on": {"first": "2027-01-01", "last": "2027-01-01"}}

    monkeypatch.setenv(NOW_OVERRIDE_ENV, "")  # the runner sets it; this restores the original afterwards
    monkeypatch.setattr(runner, "pantry_snapshot", wrong_stamp)
    _forbid_dimension_runs(monkeypatch)
    with pytest.raises(EvalSetupError):
        await runner.run_eval(dimensions=("dimension2",))


async def test_a_run_does_not_leave_the_process_on_the_pinned_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The pin is for the services a run starts. It used to stay in os.environ afterwards, so any later
    test in the same process counted pantry freshness from the pinned date."""
    import os

    import eval.runner as runner
    from eval.runner import EvalSetupError
    from mealsight.utils.pinned_clock import NOW_OVERRIDE_ENV

    async def wrong_stamp() -> dict[str, object]:
        return {"pantry_present": True, "stamped_on": {"first": "2027-01-01", "last": "2027-01-01"}}

    monkeypatch.delenv(NOW_OVERRIDE_ENV, raising=False)
    monkeypatch.setattr(runner, "pantry_snapshot", wrong_stamp)
    _forbid_dimension_runs(monkeypatch)
    with pytest.raises(EvalSetupError):
        await runner.run_eval(dimensions=("dimension2",))
    assert NOW_OVERRIDE_ENV not in os.environ
