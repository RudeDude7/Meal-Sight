# Continuous integration

Two workflows in `.github/workflows/` (the git root is the parent of `mealsight/`).

| Workflow | Runs | Secrets | API calls |
|---|---|---|---|
| `ci.yml` | every push and PR | none (placeholder env vars, not secrets) | none |
| `eval-full.yml` | **manual dispatch only; the schedule was removed** (see "Free-tier change") | `MISTRAL_API_KEY`, `GROQ_API_KEY`, `OPENWEATHER_API_KEY`, exposed to the one step that runs the suite | ~210 provider calls (120 as the harness counts runs), ~467,000 tokens; 1 h 46 min at the key's 2 requests a minute (the recorded run, 2026-12-26) |

## ci.yml (three parallel jobs)
- **backend**: `ruff check . ../scripts`, `mypy --strict mealsight eval`, `pytest`. (Tests are not yet mypy-clean; that is pre-existing debt.)
- **frontend**: `npm ci`, typecheck, lint, build.
- **matcher-gate**: builds the databases offline from the pinned recipe snapshot, runs Dimension 3, and compares it with the baseline (`--strict-data` also fails if the rebuilt reference data hashes differ from those the baseline was recorded on).

## Why the databases come from a snapshot
`*.db` files are gitignored and the recipe corpus is normally fetched live from TheMealDB, so a fresh runner has neither. `mealsight/seed/data/recipes_snapshot.json` (250 recipes, count + sha256 verified on load) makes the corpus reproducible. Refresh it with `python -m mealsight.seed.snapshot export`, then refresh the baseline, since Dimension 3's expectations are hand-derived against that data.

## Fresh-checkout seeding
A clean runner has no database files. Both the matcher-gate job and the full-eval job build them the same way: `seed_all --from-snapshot` (recipes, synonyms, substitutions, nutrition), then `scripts/reset_demo_pantry.py`, which now applies all three schemas, loads the shelf-life reference table from its committed JSON, and seeds the pantry from `test_data/demo_pantry.json`. Result on a clean directory: 90 rows. The baseline recorded content hash `f23f3314d453`; a clean build today hashes to `25a1ce931d91`, which the baseline lists under `provenance.pantry_content_equivalents` with the evidence: one row differs (`or corn` became `sweetcorn` when 91b77c4 fixed the connector handling in `normalize_ingredient`), the cookable set is identical (68 of 68) and no recipe's `can_cook` changes. It was recorded as an equivalent, not overwritten, because Dimensions 2 and 4 were measured on the old pantry and have not been re-run on the new one. The gate compares the hash (`--strict-data`) for the pantry-dependent dimensions and reports an accepted equivalent in its notes; any other hash fails. `tests/test_eval/test_pantry_baseline.py` rebuilds the pantry offline in the normal test run and fails on any hash the baseline neither recorded nor lists, so drift is caught even when the gate only runs the matcher dimension (which does not use a pantry). The runner itself records an absent pantry (`pantry_present: false`, hash `null`) instead of raising, because Dimension 3 does not use a pantry; a pantry-dependent run against an absent pantry fails the gate.

## The regression gate (`eval/compare.py`, `eval/baseline/baseline.json`)
The suite legitimately fails overall (Dimension 1 at 0.5478 vs 0.60, documented in `docs/EVALUATION.md`), so gating on the verdict would be permanently red. The gate enforces **regression** instead. It fails on: a missing dimension, a changed pass threshold, fewer cases, a score below baseline minus the per-dimension tolerance (Dimension 1: tolerance 0.035, set from a 0.031 spread across six runs: five in one session (0.485–0.492) and one five weeks later at 0.462, see EVALUATION.md section 3a), a broken safety invariant (hard-constraint violations, matcher disagreements, case defects, real databases touched), or an unreadable scorecard/baseline (exit 2, never silently green). A known-failing dimension at its known level passes. Improvements are reported with a prompt to refresh.

Refresh the baseline deliberately: `python -m eval.compare eval/results/run_X.json --update --reason "why"`, then review `git diff`. Tolerances, statuses and invariants are preserved by the refresh.

## Secrets and cost
Keys are GitHub secrets, set only on the steps that need them (preflight, suite), never echoed. Fork PRs never receive them, and the PR workflow uses none.

## Free-tier change: why the scheduled run is disabled
Mistral restructured its free tier mid-project. Measured from live `x-ratelimit` headers on 2026-11-07, `ministral-8b-2512` is **2 requests/minute (0.033 RPS) and 40,000 tokens/minute**; the Phase 1 console reading, which the limiter had been using, was 3.13 RPS and 625,000 TPM. A full run makes about 210 provider calls (the harness counts 120 pipeline runs and photos, two calls per pipeline run), which at 2 a minute took 1 h 46 min in the recorded run (2026-12-26), well past the job timeout. So `eval-full.yml` keeps its manual `workflow_dispatch` trigger and loses its `schedule`. This is a provider change, not a defect in the suite or the pipeline.

**Cost picture.** A full run is ~467,000 tokens (466,559 in the recorded run), which is about 5 cents at the rate the earlier 4-cent figure implied (about $0.10 per million tokens; not re-verified against the provider's current price list), against the account's $10 monthly included allowance (pay-as-you-go is disabled, so no charge is possible). Tokens are not the constraint; **throughput is**. A manual dispatch fails the preflight in seconds while the key allows fewer than 10 requests/minute (the `min_rpm` input can lower that, at the price of a very long run: at 2 requests a minute 1 h 46 min, so the suite step's timeout must be raised to at least 120 minutes and the job's to at least 130 before it can finish).

**Still on every PR:** Dimension 3 (no API calls, under a second) in `ci.yml`, a real regression gate on matcher arithmetic.

**To re-enable:** when `python -m eval.preflight` shows 10+ requests/minute, restore `schedule: - cron: "17 3 * * *"` under `on:` in the workflow.

## Flaky test
`test_ws_mid_run_receives_buffered_then_live_messages` was sleep-timed. It is now synchronised with `threading.Event`s (no timing assumption), so it is deterministic rather than retried. No automatic retries are used anywhere in the pipeline.

## Preflight, circuit breaker, timeouts (manual eval run)
- **Preflight** (`python -m eval.preflight`, 3-minute step timeout): one trivial call per provider, printing the HTTP status and rate-limit headers, plus each key's length and whether it has leading/trailing whitespace. Never prints a key. Fails the job in seconds on 429, 401/403, 5xx, unreachable, or a key allowed fewer than 10 requests/minute (about 210 calls wait about 21 minutes at 10 a minute and 1 h 46 min at 2, measured). Settings also strips whitespace from secrets at load time.
- **Circuit breaker** (`eval/circuit.py`): within a dimension, once at least 5 provider calls have finished, if 50% or more failed after retries (429, provider error, rejected key) the run is ABORTED: the scorecard records `aborted: true` and the reason, the suite exits 3, the job fails, and `eval.compare` refuses the scorecard (exit 2, also for `--update`). An outage is never recorded as a quality score.
- **Timeouts**: suite step 30 minutes, job 40. That fits a key allowing about 10 requests a minute or more (about 21 minutes of waiting); it does NOT fit the current key, where a run takes 1 h 46 min (measured 2026-12-26; the 11 to 17 minutes once quoted here was the old allowance). Raise them with `min_rpm` as above.
