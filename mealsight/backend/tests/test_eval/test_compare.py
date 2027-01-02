"""The regression gate (eval/compare.py): what fails the build, and what must not."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from eval.compare import BASELINE_PATH, build_baseline_update, compare, main

BASELINE = json.loads(BASELINE_PATH.read_text())
D1, D2, D3, D4, D5 = (
    "dimension1_ingredient_recognition",
    "dimension2_constraint_satisfaction",
    "dimension3_match_accuracy",
    "dimension4_freshness_prioritization",
    "dimension5_personalization",
)
D4M = "dimension4_freshness_mechanics"
INVARIANT_METRICS = {
    D2: {"total_violations": 0, "run_valid": True},
    D3: {"disagreeing_cases": [], "classification_accuracy": 1.0, "score_accuracy": 1.0},
    D4: {"case_defects": [], "real_data_untouched": True, "run_valid": True},
    D4M: {
        "case_defects": [],
        "failed_to_prioritize": [],
        "freshness_flag_wrong": [],
        "real_data_untouched": True,
        "run_valid": True,
    },
    D5: {"case_defects": [], "real_data_untouched": True, "run_valid": True},
}


def _scorecard(**overrides: Any) -> dict[str, Any]:
    """A scorecard that exactly reproduces the baseline, with per-dimension overrides applied."""
    dims = []
    for name, base in BASELINE["dimensions"].items():
        d: dict[str, Any] = {
            "name": name,
            "score": base["score"],
            "pass_threshold": base["threshold"],
            "case_count": base["case_count"],
            "passed": base["status"] != "known_failing" and base["score"] >= base["threshold"],
            "metrics": copy.deepcopy(INVARIANT_METRICS.get(name, {})),
        }
        d.update(overrides.get(name, {}))
        dims.append(d)
    return {
        "run_id": "run_test",
        **copy.deepcopy(BASELINE["provenance"]),
        "dimensions": dims,
        "pantry": {
            "pantry_present": True,
            "rows_at_run_start": BASELINE["provenance"]["pantry_rows"],
            "pantry_content_sha256": BASELINE["provenance"]["pantry_content_sha256"],
        },
    }


def _status(report: Any, name: str) -> str:
    return next(f.status for f in report.findings if f.dimension == name)


def test_a_scorecard_identical_to_the_baseline_passes_and_the_known_failure_is_not_an_alarm() -> None:
    report = compare(_scorecard(), BASELINE)
    assert report.passed
    assert _status(report, D1) == "KNOWN FAILING (at baseline)"
    assert all(_status(report, n) == "OK" for n in (D2, D3, D4, D5))


@pytest.mark.parametrize("offset", [-0.031, -0.015, 0.0, 0.015, 0.031])
def test_dimension1_run_to_run_noise_does_not_trip_the_gate(offset: float) -> None:
    # The observed run-to-run spread is 0.031 (docs/EVALUATION.md); the band is measured from the baseline.
    score = BASELINE["dimensions"][D1]["score"] + offset
    report = compare(_scorecard(**{D1: {"score": score}}), BASELINE)
    assert report.passed, "the observed 0.031 spread must be inside the band"


def test_dimension1_dropping_well_below_its_known_level_is_a_regression() -> None:
    report = compare(_scorecard(**{D1: {"score": 0.42}}), BASELINE)
    assert not report.passed and _status(report, D1) == "REGRESSION"


def test_dimension1_recovering_past_its_threshold_is_reported_not_failed() -> None:
    report = compare(_scorecard(**{D1: {"score": 0.62, "passed": True}}), BASELINE)
    assert report.passed and _status(report, D1) == "RECOVERED"


def test_the_matcher_gate_has_no_tolerance() -> None:
    report = compare(_scorecard(**{D3: {"score": 0.9688}}), BASELINE)
    assert not report.passed and _status(report, D3) == "REGRESSION"


def test_any_hard_constraint_violation_fails_even_if_the_score_barely_moves() -> None:
    sc = _scorecard()
    next(d for d in sc["dimensions"] if d["name"] == D2)["metrics"]["total_violations"] = 1
    report = compare(sc, BASELINE)
    assert not report.passed
    assert "total_violations" in next(f for f in report.findings if f.dimension == D2).detail


def test_one_case_of_noise_in_dimension_5_is_tolerated_two_are_not() -> None:
    assert compare(_scorecard(**{D5: {"score": 0.9444}}), BASELINE).passed
    assert not compare(_scorecard(**{D5: {"score": 0.8889}}), BASELINE).passed


def test_dimension4_mechanics_has_no_tolerance_and_the_outcome_tolerates_exactly_one_flake() -> None:
    """The mechanics make no model call, so identical code gives an identical score: one case lower is a
    regression. The outcome is a model's pick, and the model is not deterministic even at temperature 0
    (d4_03, 2027-01-01): one case of 15 (0.0667) may flap, two are a regression."""
    assert BASELINE["dimensions"][D4M]["tolerance"] == 0.0
    assert not compare(_scorecard(**{D4M: {"score": 0.9333}}), BASELINE).passed
    assert BASELINE["dimensions"][D4]["tolerance"] == 0.067
    assert compare(_scorecard(**{D4: {"score": 14 / 15}}), BASELINE).passed  # one flake
    assert not compare(_scorecard(**{D4: {"score": 13 / 15}}), BASELINE).passed  # two


def test_an_invalid_run_is_a_regression_even_when_the_measured_score_is_perfect() -> None:
    """Too many unmeasured cases (provider failures) make a score over the rest meaningless."""
    for name in (D2, D4, D4M, D5):
        broken = {"metrics": {**INVARIANT_METRICS[name], "run_valid": False}}
        report = compare(_scorecard(**{name: broken}), BASELINE)
        assert not report.passed, name
        assert "run_valid" in next(f for f in report.findings if f.dimension == name).detail


def test_a_lowered_pass_threshold_is_a_regression_even_if_the_score_is_unchanged() -> None:
    report = compare(_scorecard(**{D1: {"pass_threshold": 0.45}}), BASELINE)
    assert not report.passed
    assert "threshold changed" in next(f for f in report.findings if f.dimension == D1).detail


def test_silently_dropped_cases_or_a_missing_dimension_fail() -> None:
    assert not compare(_scorecard(**{D5: {"case_count": 15}}), BASELINE).passed
    sc = _scorecard()
    sc["dimensions"] = [d for d in sc["dimensions"] if d["name"] != D4]
    report = compare(sc, BASELINE)
    assert not report.passed and _status(report, D4) == "REGRESSION"


def test_extra_cases_are_a_note_not_a_failure() -> None:
    report = compare(_scorecard(**{D5: {"case_count": 25}}), BASELINE)
    assert report.passed and any("refresh it" in n for n in report.notes)


def test_a_real_database_being_touched_fails_the_isolated_dimensions() -> None:
    sc = _scorecard()
    next(d for d in sc["dimensions"] if d["name"] == D5)["metrics"]["real_data_untouched"] = False
    assert not compare(sc, BASELINE).passed


def test_only_limits_the_comparison_to_the_named_dimension() -> None:
    sc = _scorecard(**{D1: {"score": 0.1}})
    assert compare(sc, BASELINE, only={"dimension3"}).passed
    assert len(compare(sc, BASELINE, only={"dimension3"}).findings) == 1


def test_strict_data_fails_when_the_rebuilt_reference_data_differs() -> None:
    sc = _scorecard()
    sc["data_versions"]["recipe_corpus"] = "000000000000"
    assert compare(sc, BASELINE).passed, "without --strict-data a provenance difference is only a note"
    assert any("recipe_corpus" in n for n in compare(sc, BASELINE).notes)
    strict = compare(sc, BASELINE, strict_data=True)
    assert not strict.passed and "recipe_corpus" in strict.findings[-1].detail


def test_refreshing_the_baseline_keeps_tolerances_and_statuses() -> None:
    sc = _scorecard(**{D4: {"score": 1.0}, D1: {"score": 0.51}})
    new = build_baseline_update(sc, BASELINE, "test")
    assert new["dimensions"][D4]["score"] == 1.0
    assert new["dimensions"][D4]["tolerance"] == BASELINE["dimensions"][D4]["tolerance"]
    assert new["dimensions"][D1]["status"] == "known_failing"  # a score alone does not relabel it
    assert new["update_reason"] == "test"


def test_a_refresh_records_which_run_and_data_measured_each_dimension() -> None:
    """A baseline can be refreshed one dimension at a time, so each entry carries its own provenance."""
    sc = _scorecard(**{D4: {"score": 1.0}})
    sc["run_id"] = "run_test"
    sc["pantry"] = {"fixture_sha256": "fx", "pantry_content_sha256": "pc", "rows_at_run_start": 90}
    new = build_baseline_update(sc, BASELINE, "test")
    measured = new["dimensions"][D4]["measured_in"]
    assert measured["run"] == "run_test"
    assert measured["pantry_fixture_sha256"] == "fx"
    assert measured["pantry_rows"] == 90
    assert measured["recipe_corpus"] == sc["data_versions"]["recipe_corpus"]


def test_a_refresh_never_changes_any_tolerance() -> None:
    sc = _scorecard(**{D1: {"score": 0.40}, D2: {"score": 0.9}, D3: {"score": 0.9}, D4: {"score": 0.5}})
    new = build_baseline_update(sc, BASELINE, "test")
    for name, base in BASELINE["dimensions"].items():
        assert new["dimensions"][name]["tolerance"] == base["tolerance"], name


def test_the_committed_tolerances_are_pinned() -> None:
    """Changing a tolerance is a deliberate, reviewed edit of the baseline: it must show up here too."""
    assert {n: b["tolerance"] for n, b in BASELINE["dimensions"].items()} == {
        D1: 0.035,
        D2: 0.02,
        D3: 0.0,
        D4M: 0.0,
        D4: 0.067,
        D5: 0.06,
    }


def test_dimension1_inside_the_band_is_noise_and_below_it_is_a_regression() -> None:
    base = BASELINE["dimensions"][D1]["score"]
    tol = BASELINE["dimensions"][D1]["tolerance"]
    inside = compare(_scorecard(**{D1: {"score": base - tol + 0.002}}), BASELINE)
    assert inside.passed, "ordinary variance inside the band must not fail the gate"
    below = compare(_scorecard(**{D1: {"score": base - tol - 0.01}}), BASELINE)
    assert not below.passed
    finding = next(f for f in below.findings if f.dimension == D1)
    assert finding.status == "REGRESSION"


def test_cli_exit_codes(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text(json.dumps(_scorecard()))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_scorecard(**{D3: {"score": 0.5}})))
    assert main([str(good)]) == 0
    assert main([str(bad)]) == 1
    assert main([str(tmp_path / "missing.json")]) == 2, "a gate that cannot run must not read as passing"
    assert main([str(good), "--update"]) == 2, "--update needs a reason"


def test_the_committed_baseline_is_well_formed() -> None:
    assert set(BASELINE["dimensions"]) == {D1, D2, D3, D4M, D4, D5}
    for name, base in BASELINE["dimensions"].items():
        assert {"score", "threshold", "case_count", "tolerance", "status", "reason"} <= set(base), name
    assert BASELINE["dimensions"][D1]["status"] == "known_failing"
    assert BASELINE["dimensions"][D3]["tolerance"] == 0.0


def test_an_absent_or_different_pantry_fails_the_pantry_dependent_dimensions_strictly() -> None:
    absent = _scorecard()
    absent["pantry"] = {"pantry_present": False, "rows_at_run_start": None, "pantry_content_sha256": None}
    strict = compare(absent, BASELINE, strict_data=True)
    assert not strict.passed
    assert "ABSENT" in next(f.detail for f in strict.findings if f.dimension == "provenance")
    other = _scorecard()
    other["pantry"]["pantry_content_sha256"] = "000000000000"
    assert not compare(other, BASELINE, strict_data=True).passed


def test_the_matcher_gate_does_not_need_a_pantry() -> None:
    """Dimension 3 carries its own pantry state: an absent pantry is a note there, never a failure."""
    absent = _scorecard()
    absent["pantry"] = {"pantry_present": False, "rows_at_run_start": None, "pantry_content_sha256": None}
    report = compare(absent, BASELINE, only={"dimension3"}, strict_data=True)
    assert report.passed
    assert any("pantry content" in n for n in report.notes)


# --------------------------------------------------------------------
# a pantry hash the baseline names as an equivalent, and one it does not
# --------------------------------------------------------------------

EQUIVALENT = "25a1ce931d91"


def test_the_committed_baseline_records_each_equivalent_pantry_with_its_evidence() -> None:
    first, second, third = BASELINE["provenance"]["pantry_content_equivalents"]
    assert first["sha256"] == EQUIVALENT and first["since_commit"] == "91b77c4" and first["rows"] == 90
    assert (
        second["sha256"] == "2770ba40819c" and second["rows"] == 89
    )  # strawberry in + strawberry = one item
    assert (
        third["sha256"] == "943fc298df17" and third["rows"] == 88
    )  # cream semi skimmed merges; ground ginger apart
    for entry in (first, second, third):
        assert {"difference", "effect", "why_not_rerecorded", "verified"} <= set(entry)


# The baseline was recorded on the equivalent pantry itself, so these tests put the original pantry hash
# back to exercise the mechanism: a baseline recorded on one hash accepting a run on another that it names
# as equivalent.
ORIGINAL_PANTRY = "f23f3314d453"


def _baseline_on_the_original_pantry() -> dict[str, Any]:
    old = copy.deepcopy(BASELINE)
    old["provenance"]["pantry_content_sha256"] = ORIGINAL_PANTRY
    return old


def test_a_recorded_equivalent_pantry_is_accepted_out_loud_even_for_the_pantry_dependent_dimensions() -> None:
    old = _baseline_on_the_original_pantry()
    sc = _scorecard()
    sc["pantry"]["pantry_content_sha256"] = EQUIVALENT

    report = compare(sc, old, strict_data=True)

    assert report.passed
    note = next(n for n in report.notes if "pantry content" in n)
    assert "recorded equivalent" in note and "or corn" in note and "Accepted" in note


def test_any_other_pantry_hash_still_fails_strictly_and_a_note_is_not_an_acceptance() -> None:
    sc = _scorecard()
    sc["pantry"]["pantry_content_sha256"] = "123456789abc"

    assert not compare(sc, BASELINE, strict_data=True).passed
    assert not any("recorded equivalent" in n for n in compare(sc, BASELINE).notes)


def test_a_baseline_with_no_equivalents_accepts_nothing() -> None:
    bare = _baseline_on_the_original_pantry()
    del bare["provenance"]["pantry_content_equivalents"]
    sc = _scorecard()
    sc["pantry"]["pantry_content_sha256"] = EQUIVALENT

    assert not compare(sc, bare, strict_data=True).passed


def test_refreshing_the_baseline_keeps_the_recorded_equivalents() -> None:
    sc = _scorecard()
    sc["pantry"] = {"fixture_sha256": "fx", "pantry_content_sha256": "pc", "rows_at_run_start": 90}

    updated = build_baseline_update(sc, BASELINE, "test refresh")

    assert (
        updated["provenance"]["pantry_content_equivalents"]
        == BASELINE["provenance"]["pantry_content_equivalents"]
    )


def test_baseline_notes_are_printed_with_every_report() -> None:
    baseline = copy.deepcopy(BASELINE)
    baseline["notes"] = [{"topic": "clock", "text": "scores depend on the hour unless pinned"}]
    report = compare(_scorecard(), baseline)
    assert any("baseline note [clock]: scores depend on the hour unless pinned" in n for n in report.notes)
    without = {k: v for k, v in BASELINE.items() if k != "notes"}
    assert not any("baseline note" in n for n in compare(_scorecard(), without).notes)
