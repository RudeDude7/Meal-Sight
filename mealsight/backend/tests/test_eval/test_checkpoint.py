"""A crash in a later dimension must not discard the dimensions that already finished (2027-01-01: a full run
lost Dimensions 1 to 4 to a service that would not start in Dimension 5, and nothing had been saved)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eval import runner
from eval.compare import main as compare_main
from eval.models import DimensionResult


def _result(name: str, score: float) -> DimensionResult:
    return DimensionResult(
        name=name,
        pass_threshold=0.5,
        score=score,
        passed=score >= 0.5,
        metrics={},
        case_count=1,
        api_calls=0,
        total_tokens=0,
        wall_clock_seconds=1.0,
    )


async def _noop() -> None: ...


@pytest.fixture
def quiet_runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    async def no_pantry() -> dict[str, Any]:
        return {"pantry_present": False}

    async def no_data() -> dict[str, str]:
        return {}

    monkeypatch.setattr(runner, "pantry_snapshot", no_pantry)
    monkeypatch.setattr(runner, "data_versions", no_data)
    monkeypatch.setattr(runner, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(runner, "close_all", _noop)
    return tmp_path


async def test_a_crash_in_a_later_dimension_keeps_the_earlier_ones(
    monkeypatch: pytest.MonkeyPatch, quiet_runner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    async def first(case_limit: int | None = None) -> DimensionResult:
        return _result("dimension1_a", 0.9)

    async def second(case_limit: int | None = None, sampled: bool = False) -> DimensionResult:
        return _result("dimension2_b", 0.8)

    async def third(case_limit: int | None = None) -> DimensionResult:
        raise RuntimeError("One or more MCP servers failed to start: pantry_manager")

    monkeypatch.setattr(runner, "run_dimension1", first)
    monkeypatch.setattr(runner, "run_dimension2", second)
    monkeypatch.setattr(runner, "run_dimension3", third)

    scorecard = await runner.run_eval(dimensions=("dimension1", "dimension2", "dimension3"))

    checkpoint = json.loads(next(quiet_runner.glob("checkpoint_*.json")).read_text())
    assert checkpoint["completed"] == ["dimension1_a", "dimension2_b"]
    assert [d["score"] for d in checkpoint["dimensions"]] == [0.9, 0.8]
    assert set(checkpoint["git"]) == {"commit", "dirty", "diff_sha256"}, "so a merge can be checked for drift"

    assert scorecard.aborted and not scorecard.passed
    assert [d.name for d in scorecard.dimensions] == ["dimension1_a", "dimension2_b"]
    assert "RuntimeError" in (scorecard.abort_reason or "") and "2 completed" in (
        scorecard.abort_reason or ""
    )
    card = next(quiet_runner.glob("run_*.json"))
    assert compare_main([str(card), "--update", "--reason", "x"]) == 2, "a crashed run is never a baseline"
    capsys.readouterr()


async def test_a_clean_run_is_unchanged_by_the_checkpoint(
    monkeypatch: pytest.MonkeyPatch, quiet_runner: Path
) -> None:
    async def first(case_limit: int | None = None) -> DimensionResult:
        return _result("dimension1_a", 0.9)

    monkeypatch.setattr(runner, "run_dimension1", first)
    scorecard = await runner.run_eval(dimensions=("dimension1",))
    assert scorecard.passed and not scorecard.aborted and scorecard.abort_reason is None
    assert json.loads(next(quiet_runner.glob("checkpoint_*.json")).read_text())["completed"] == [
        "dimension1_a"
    ]
