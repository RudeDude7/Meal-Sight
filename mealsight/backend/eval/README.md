# MealSight eval

Run from `backend/`: `PYTHONPATH=. .venv/bin/python -m eval [dimension1 ... dimension5 | dimension4_mechanics | dimension4_outcome] [--limit N] [--sampled]`
(no argument runs all five; every run is pinned to 16:00, see the 2026-12-26 entries).
Every run writes one JSON scorecard to `eval/results/` and records model ids, prompt hashes, git commit
(plus whether the working tree was dirty and a hash of the uncommitted changes), a timestamp, and the
pantry fixture hash.

Before a run, reset the pantry so every run starts from identical conditions:
`PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py --eval-clock` (no API calls; backs up first). `--eval-clock`
stamps the rows at the evaluation's pinned date (`eval/clock.py`), and freshness is counted from that date, so the days each
item has left do not depend on how long after the reset the run starts. `python -m eval dimension2` refuses a pantry stamped on any
other date (exit 2, nothing scored).

## Dimensions implemented

- **Dimension 1, ingredient recognition.** Real `analyze_fridge_photo` over all 30 photos, scored by
  `eval/matching.py` against `test_data/eval_cases/image_ground_truth.csv`. Pass threshold F1 0.60.
- **Dimension 2, constraint satisfaction.** 55 natural-language cases (30 originally, 25 added after the first run) through the
  full pipeline. Hard constraints (dietary, cook time, servings, avoid lists) are binary and checked against the hand-authored
  constraints in `eval/cases.py` as well as what the pipeline extracted; dietary restrictions are verified by INGREDIENT with the
  scorer's own word list (see the 2026-12-26 entry below). Soft constraints (cuisine; protein when a case sets one) are scored
  separately against their own threshold (0.5). Honest refusal passes only on cases authored as unsatisfiable; a satisfiable
  request that is refused fails.
- **Dimension 3, match accuracy.** 32 hand-derived cases (`eval/cases3.py`) check the matcher's numeric score and its
  per-ingredient classification separately. No model calls.
- **Dimension 4, freshness prioritization.** 15 cases (`eval/cases4.py`), each a pantry with an item near expiry. Reported as two
  entries: `dimension4_freshness_mechanics` (no model call; must be exact) and `dimension4_freshness_prioritization` (the
  end-to-end outcome with the real model).
- **Dimension 5, personalization.** 20 cases (`eval/cases5.py`): a profile is seeded and the recommendation must align with it.

## What the Dimension 1 headline figure does and does not measure

The vision benchmark (`scripts/benchmark_vision.py`, prompts A-current / B-conservative / C-grounded)
sends the original **pipe-delimited** prompt format (`item | confidence: ... | location: ...`). The
production prompt (`mealsight/perception/prompt.py::VISION_PERCEPTION_PROMPT`) is the **JSON-extended
variant** of B-conservative: same wording and the same "say so if you cannot identify anything" permission,
but asking for a JSON object with quantity, unit and freshness per item.

**The two have not been compared directly.** The prompt-selection result (B ranks first, within noise of C,
about 0.06 ahead of A on ministral-8b-2512) comes from the pipe-delimited format. The Dimension 1 figure in
the scorecard is measured on the production JSON prompt, so it is a near-neighbour of what the benchmark
selected, not the same prompt. A format effect, in either direction, is possible and unmeasured.

## Scorer corrections that make older figures non-comparable

The earlier Dimension 1 figures (F1 0.64 on mistral-medium-2505, 0.55 on ministral-8b-2512) are
superseded: a photo where the model identifies nothing now counts as zero rather than being dropped, and
"green onion" no longer matches "onion". Both can only lower a score. Dimension 2 enforces authored
constraints, whole-word avoid matching, and a verdict that requires every case to pass.

## Scorer fixtures

`tests/test_eval/test_scorer_fixtures.py` holds known-answer cases (exact 1.0, exact 0.0, near-misses,
honest refusal passes, dietary violation fails) that the scorers must pass before any number is trusted.

## Dimension 2 findings and corrections (2026-11-06)

First full run: `run_1793926853` (20 of 30 passed, 0 violations, 10 refusals). Diagnosis and
follow-up changes, kept here so the history does not have to be reconstructed:

- **Profile cook-time default was enforced as a hard cap.** `preferred_cook_time_minutes` (30,
  `DEFAULT_PROFILE_VALUES`, never written by the user) was copied into the request and sent to
  search as a filter. `UnifiedMealRequest.max_cook_time_is_default` now records provenance; only a
  stated limit filters (and the scorer enforces only stated limits). A default only nudges ranking
  (`DEFAULT_TIME_FIT_WEIGHT`).
- **Search relaxed only on an empty set, not on "nothing cookable".** Cuisine and the system's
  meal-type guess now relax when no candidate can be cooked from the pantry. Dietary restrictions and
  a stated cook time never relax on that path.
- **Three authored expectations were wrong** (d2_10, d2_12, d2_30). Corrected in
  `eval/cases.py::CORRECTIONS` with the reason; the first run's scorecard keeps the originals.
  d2_10 had "passed" a refusal for the wrong reason.
- **Extraction filed "nut-free" under `avoid_ingredients` instead of `dietary_restrictions`.** Measured
  before the fix (10 reps per case, temperature 0, post-normalization): nut-free present in
  `dietary_restrictions` in 0/10 (d2_05), 0/10 (d2_09), 3/10 (d2_10) and 10/10 (d2_15); every other restriction
  (vegan, vegetarian, gluten-free, dairy-free) 10/10 in every case. In the failing runs the restriction was
  not lost, it moved to `avoid_ingredients=["nut"]`, and **nothing in the single-request pipeline
  enforced `avoid_ingredients`** (prompt text only). Fixed in two layers: `mealsight/matching/avoid.py`
  excludes recipes in code (whole-word, allergen groups), and `mealsight/perception/restrictions.py`
  unions pattern-detected restrictions into the model's output. After the fix nut-free is present
  10/10 in every case. See the guarantee and its limits in the restrictions module docstring.
- The eval's own `AVOID_GROUPS` stays a separate copy of the production one on purpose, so the scorer
  is an independent check on the filter and not a mirror of it.

## Default cook-time nudge and cuisine cases (2026-11-06)

**Nudge weight.** 14 requests that state no time (profile default 30 min), full pipeline, weights
interleaved per request. Selection rule fixed before running: the smallest weight at which >=80% of top-ranked
recipes fall within the preference, with no more than 0.25 of match score given up and every pick cookable.

| weight | top-ranked within 30 min | final pick within 30 min | top-1 changed vs 0.0 | max / mean match given up |
|---|---|---|---|---|
| 0.00 | 0/14 | 3/14 | 0 | 0.00 / 0.000 |
| 0.05 | 1/14 | 7/14 | 1 | 0.08 / 0.006 |
| 0.15 | 13/14 | 8/14 | 13 | 0.11 / 0.067 |
| 0.25 | 13/14 | 7/14 | 13 | 0.11 / 0.067 |

Chosen: **0.15**. Two caveats recorded honestly: (1) the first sweep was invalid. `_composite_score` was being
rebuilt for the repetition-checked top candidates WITHOUT the time term, so the nudge vanished for exactly those
recipes, and the sweep script patched the function object instead of the module. Both fixed, with a regression
test. (2) The weight controls the RANKING, not the final recommendation: the reasoning model makes the final pick
and followed the ranking only partly (final pick within 30 min: 57% at 0.15). Adding soft cook-time wording to the
reasoning prompt did not change that (15/28 over two repetitions), so it was reverted. Making the default govern
the final pick would mean choosing the top cookable candidate in code and using the model only to explain; that is
an architecture change and has not been made.

**Cuisine cases.** Ten cases (d2_31 to d2_40) added after the first run, labelled attainable or not against the
cookable list before being run. The headline soft score is the hit rate over cases where the seeded pantry can
cook a recipe of the cuisine; unattainable ones exercise the honest-miss path and are reported separately.

## Cuisine label fix (2026-11-06)

Search matched cuisine by exact string, but the corpus mixes country names (India, France, Netherlands, United
States) with demonyms (the other 20). "Indian" and "French" matched nothing, and the reasoning layer then claimed
"None of the candidates is Indian cuisine" while Chicken Handi was cookable. All cuisine comparisons (search, the
soft scorer, the reasoning facts) now go through `mealsight/matching/cuisine.py`; every one of the 24 corpus
labels has a family (country, demonym, variants), matching is case-insensitive and works in both directions, and
a real-corpus test fails if a seeded label has no family.

Soft cuisine score, before and after: run_1793975487 (before) headline 0.857 (6/7 attainable) but d2_33's hit was
luck (cuisine had been dropped, and the pick happened to be French), so the real rate was 5/7 = 0.714; pooled 0.5.
run_1793976350 (after, 3 more cases) headline 1.0 (9/9 attainable), pooled 0.6 (9/15); all 6 unattainable cases
are honest misses. Three cases added (d2_41 to d2_43, one per name form still untested).

## Dietary restrictions with no corpus tag (2026-11-06)

12 of the 17 restrictions in the extraction vocabulary have no tag in the recipe corpus, and search applied each as
a hard tag filter, so a request carrying one matched nothing and was refused (`dietary_filters=["peanut_free"]` ->
0 recipes; nut_free -> 222). `mealsight/matching/diet.py` now classifies every restriction into exactly one of:
tag-backed (vegetarian, vegan, dairy-free, gluten-free, nut-free), ingredient-enforced (peanut-free, shellfish-free,
soy-free, egg-free, pescatarian, halal, kosher), or unenforced (low-sodium, low-fat, low-carb, keto, paleo). An import-time
assertion fails if the extraction vocabulary and these groups ever differ.

- halal and kosher are PARTIAL: pork/alcohol (halal) and pork/shellfish/meat-with-dairy (kosher) are excluded; slaughter
  and certification cannot be verified from a recipe, and the answer says so. The scorer fails the case if it does not.
- The nutritional restrictions are declined, not filtered: over all 250 recipes calculate_nutrition has >80% ingredient
  coverage for 189, but the figures come from rough unit conversions and are wrong even there (Kumpir, a baked-potato dish,
  13 g carbs per serving and tagged low_carb; Creamy Tomato Soup 241 g; sodium 6 mg to 33,192 mg; median fat 60 g).
  They are disclosed as "NOT ENFORCED" instead.
- Cases d2_44 to d2_55 added after this fix. d2_06 (keto) expectation changed from refusal to recommendation-with-
  disclosure, recorded in cases.py CORRECTIONS.

## Dimension 3: match accuracy (2026-11-06)

30 cases (`eval/cases3.py`) whose expected outcomes were derived by hand from the recipe rows, the synonym and
substitution tables and the matcher's documented rules, never from running the matcher. The harness runs the
production `match_recipe_by_id` and compares the numeric score (tolerance 0.001) and the per-ingredient
classification (exact multisets of canonical names) SEPARATELY; a case passes only if both are right, plus can_cook
and avoid-list exclusion. No API calls.

First run (run_1793982333): 27/30, three disagreements. d3_13 and d3_19 were my derivation error (I treated "cube" as a
stripped container word; it is not in the list), corrected in `cases3.py` with a note. d3_28 ("Garlic Clove" with garlic in
the pantry) is a real matcher defect: it reports garlic missing, which affects 25 of 250 recipes. d3_07 was later replaced
(its protected-term logic could not fail, see the mutation check). Provenance now also records the extraction prompt,
the lexicons/rule sets/weights (`component_versions`) and the reference tables (`data_versions`), see `eval/provenance.py`.

## Dimension 3 follow-up (2026-11-06)

- `match_rank` and the search viability probe called the matcher without the user's dietary restrictions or avoid list, so
  the matcher's rejection of a forbidden substitute never ran in the live pipeline (a dairy-free user with Greek yogurt in the
  pantry was offered it for mayonnaise). Both now pass them; the matcher also judges substitutes against ingredient-enforced
  restrictions (peanut-free, pescatarian, halal ...) by ingredient rules, not by a corpus tag that does not exist, and refuses
  a substitute containing an avoided ingredient. A restriction the system cannot verify never vetoes a substitute.
- Fused unit/form names found by auditing all 495 distinct normalized ingredient names, now synonyms of their base: garlic
  clove, basil leaf, tarragon leaf, fennel bulb, mozzarella ball, chicken/vegetable stock cube. Deliberately NOT collapsed:
  bay leaf, cinnamon stick, lemon juice/zest, orange zest, gelatine leaf (different things).
- Dimension 3 now has 32 cases (d3_31, d3_32 cover stock cube vs stock in both directions). Run: run_1793991757, 32/32.

## Dimensions 4 and 5 (2026-11-06)

**Isolation.** Each case runs against a throwaway pantry and profile database (`eval/isolation.py`): the three MCP
servers are pointed at temp files through `MCPClientManager(env=...)`, the files are recreated from the real schema
before every case, and the table row counts are asserted zero (`reset()` raises otherwise). Seeded state is read back
through the servers' own read functions and compared with the request (`verify_pantry`, `verify_profile`). The real
pantry, user and recipe database files are SHA-256 fingerprinted before and after each dimension and must be
unchanged (`real_data_untouched`).

**Dimension 4 (freshness, 15 cases, threshold 0.80).** A case fails only if a cookable recipe used an expiring, usable
item and the recommendation neither used one nor was correctly out-scored by a hand-computed composite. Items more than
2 days past shelf life are waste and must not be reported as opportunities. First run run_1793993547: 12/15, of which d4_13
was a bug in my case-construction helper (butter is a staple, so asking for it to expire left it fresh); the harness caught it
as a case defect. Corrected run run_1793993811: 13/15. Both failures (d4_06, d4_09) are the reasoning step overriding a
correct ranking: match_rank put the expiring-item recipe first (composites 0.705 and 0.552, equal to the hand values) and the
model then chose Kumpir "for its cook time". One mechanism fault: the freshness flag is not set when the pantry item and the
recipe line differ in name (d4_08, chicken thigh vs "chicken"); it did not change that outcome.

**Dimension 5 (personalization, 15 cases, threshold 0.80).** Recipe pairs that tie exactly under default scoring, each
used with opposite profiles where possible. First run run_1793997836: 9/15; the corrected harness (a dislike case's default
best is the disliked recipe by design, which my first defect check wrongly rejected) gave run_1793999325: 11/15. Findings: learned
cuisine preferences have NO effect on ranking (`_cuisine_score` lowercases the cuisine but profile keys keep their logged
capitalisation); the profile's `protein_preference` is neither merged into the request nor shown to the model; stored
dislikes are enforced only by the model reading a prompt line; a profile `dietary_restrictions` entry is ignored entirely
(probe, not scored). `passed_without_scoring_support` lists passes that came from tie-breaking.

**Combined five-dimension run, run_1794000391 (2026-11-06): overall FAIL.** D1 0.489 (threshold 0.60) FAIL; D2 55/55 PASS;
D3 32/32 PASS; D4 14/15 = 0.933 PASS; D5 11/15 = 0.733 (threshold 0.80) FAIL. Dimension 4 is not stable between runs, because
the final pick is a language-model choice: across the three runs its failures were {d4_06, d4_09}, {d4_06, d4_09} and {d4_13},
each time the model overriding a ranking that put the expiring-item recipe first. Dimension 5's failures were identical in both
of its runs (d5_01, d5_03, d5_06, d5_07).

## Profile-application fixes (2026-11-07)

Dimension 5 had found that parts of the saved profile never reached the pipeline. Fixed, and audited field by field:
saved `dietary_restrictions` are now unioned with the request in fusion (so they take the same search, ingredient-rule,
substitute and explanation path as a stated restriction, in the recommendation pipeline and the meal planner); saved
`disliked_ingredients` are enforced in code by `match_rank` (a recipe containing one is left out while another cookable
option remains, and kept, flagged and disclosed, when it would otherwise leave nothing); learned cuisine scores are keyed by
canonical cuisine label where they are stored (`scoring.py`) and read (`profile.py`) and looked up by cuisine family
(`lookup_cuisine_score`), which also merges legacy spellings with no migration; `protein_preference` is merged into the request as
a default a stated protein overrides; and the freshness flag compares canonical forms and honours specificity. `cooking_skill`
and `budget_sensitivity` still reach only the model as prompt text, and the learned protein scores are still not read by ranking.
Dimension 5 gained d5_16 to d5_18 (recorded in `cases5.py`; the original 15 are unchanged), 18 cases at the same 0.80 threshold. d5_19 and d5_20 were added on 2026-12-12 for per-recipe rating feedback (20 cases, same threshold).


## Dimension 2 checks ingredients for ALL dietary restrictions, including the five with a corpus tag (2026-12-26)

Until this date the five tag-backed restrictions (vegetarian, vegan, dairy-free, gluten-free, nut-free) were verified by
asking whether the recommended recipe CARRIED THE TAG. The filter selects on that tag, so the check compared the filter's
output with the filter's own input and could not fail: it scored 1.000 while Kedgeree, Oxtail with broad beans and
Pilchard puttanesca were tagged vegetarian. The scorer now reads the recipe's ingredient list for those five as it already
did for the other twelve.

The word lists it uses are the scorer's OWN (`eval/dimension2.py`), deliberately not imported from
`mealsight.matching.diet`. The corpus tags and the production filter are both derived from that module, so pointing the
scorer at it would make the check circular again. `tests/test_eval/test_scorer_fixtures.py` asserts that `eval.dimension2`
imports nothing from `mealsight.matching` except the cuisine table. A term added to one list does not reach the other:
when the lexicon learns a new ingredient, add it here too, by hand, after thinking about it separately.

The tag-presence violation (`missing required dietary tag`) was removed. A clean recipe that lacks a tag is not a harm.

## The clock, the Dimension 4 split, unmeasured cases, and the re-recorded baseline (2026-12-26)

(The Dimension 2 change of the same day is the entry above. The standing record is `docs/EVALUATION.md` sections 2 and 3b.)

**The clock is pinned.** The pipeline reads the time of day (`get_context_signals`) and derives a meal type, and the meal type decides
which recipes are searched: 15:00-16:59 "snack" includes desserts, 17:00-20:59 "dinner" is main and side dishes only. Dimension 4's
cases were written for the snack window, so identical code scored 15/15 for a run that started at 16:20 and 12/15 for one that started
at 18:01 (d4_02, d4_06, d4_13; a trace of those three cases, 12 of 12 attempts, showed the same ranking and prompt before the model call
every time). `eval/clock.py` holds `PINNED_NOW` (2026-12-26T16:00:00) and the eval's own view of what a snack-hour request may see
(`SNACK_MEAL_TYPES`, not imported from the search code); `eval.runner` sets `MEALSIGHT_NOW` for every dimension, and the scorecard
records `eval_clock`. `MEALSIGHT_NOW` is a seam in `get_context_signals` that does nothing unless set. Dimension 5's aligned-set
computation uses the same meal-type view. **Not measured:** freshness at dinner hours, and whether Dimensions 2 and 5 depend on the
clock (both have only run in lunch and snack hours).

**Dimension 4 is two scorecard entries over the same 15 cases.** `dimension4_freshness_mechanics` (threshold 1.0, tolerance 0) runs the
real pipeline with the extraction and reasoning provider calls replaced by stubs, so nothing in it is stochastic; it checks the
expiring and waste lists, every freshness flag and the ranking order. `dimension4_freshness_prioritization` (name kept; threshold 0.80,
tolerance 0) is the end-to-end outcome with the real model. `python -m eval dimension4` runs both; `dimension4_mechanics` and
`dimension4_outcome` run either alone.

**The eval's freshness rule is rewritten from intent** (`eval/analysis.py`, nothing imported from `mealsight.matching`): expired food
earns nothing; urgency is (4 - days left) / 4 for 0 to 3 days; the credit is 0.15 x min(1, sum of urgencies). It replaces a flat +0.15
and a "two days past is still usable" rule. d4_06 (thyme at -2 days) now expects `no_opportunity` (`cases4.py` `CORRECTIONS`, the
original kept). Items inside the grace window are still reported as expiring and still matched; they earn no credit.

**A case that ends in a provider error is unmeasured, not failed** (Dimensions 2, 4, 5; `eval/circuit.py`, `lost_a_call`). It is left
out of the score and listed under `unmeasured_cases`; more than 2 in a dimension and the dimension fails (`run_valid` false, a baseline
invariant). Before this a Mistral 429 on d4_01's extraction call scored as a freshness failure (the 0.933 in one pinned repeat).
Dimension 1 still scores a failed call as zero.

**The baseline was re-recorded from one scorecard**, `run_1798341095` (commit `c18b625`, clean tree, clock pinned, no unmeasured cases):
D1 0.5478 (known failing, inside 0.035), D2 1.000 (55), D3 1.000 (32), D4 mechanics 1.000, D4 outcome 1.000 (15), D5 1.000 (20); 466,559
tokens, 1 h 46 min. Scores and the four moved provenance hashes (`diet_groups`, `avoid_groups`, `ranking_weights`, `recipe_corpus`) were
recorded together in one `--update`; no threshold changed. The Dimension 4 outcome tolerance went from 0.07 to 0. The baseline now has a
top-level `notes` list that every report prints (the clock, Dimension 4's history, d4_13, the d4_06 rule change, dinner hours,
Dimensions 2 and 5, unmeasured cases). d4_13 failed in all 7 recorded runs from 2026-11-06 to 2026-12-11 and in a dinner-hour re-run,
and passed in all 5 since; the cause of the change is not established. Pinned Dimension 4 outcome repeats before it: 1.000, 0.933, 1.000.

**Attainability labels re-derived (2026-12-26, third round).** `cases.py` said its labels were derived against 68 of 250 recipes cookable;
the demo pantry has 73 now (water and ice stopped being shoppable on 2026-12-21). All 55 Dimension 2 labels (`expect_refusal` and
`cuisine_attainable`) were re-derived with the scorer's own checks and no provider call, in three views (whole corpus; the 16:00 snack-hour
view; snack-hour with restriction-aware matching). One changed: d2_28 `cuisine_attainable` False to True (Pizza Express Margherita is
cookable again); the other 54 held, `d2_15` is still the only unsatisfiable case. The Dimension 4 and 5 labels (expected situation, waste
and expiring lists, hand-derived aligned recipes) are re-derived on every run as case-defect checks; Dimension 3's are checked every run
against the matcher (32/32). A `CORRECTIONS` entry records it. The soft metrics re-score from the recorded scorecard's per-case data (no
re-run): headline 1.000 over 11 attainable cases instead of 10, unexpected hits none.

## Provenance has moved since the 2026-12-26 baseline; the re-record is owed (2026-12-29)

The committed baseline (`eval/baseline/baseline.json`) was recorded from one scorecard, `run_1798341095`, on 2026-12-26 (commit
`c18b625`). Code and data have changed since, and nothing has been re-run: no full evaluation has been recorded after that
date. Rebuilding the databases from the committed snapshot on 2026-12-29 and running Dimension 3 (no model calls: 32 cases, 1.000,
equal to the baseline score) with the gate, `python -m eval.compare <card> --only dimension3 --strict-data`, gives five provenance
values that differ from the baseline's:

| Provenance value | Baseline | Now | What moved it |
|---|---|---|---|
| `data_versions.recipe_corpus` | `42f091e503d0` | `3747d1926195` | the recipe data: tablespoon spellings (2026-12-27), mixed fractions and bracketed equivalents (2026-12-28), and the reparse of the committed snapshot |
| `prompt_versions.extraction_prompt` | `5ab13971be57` | `3f0c51cdd6fd` | the extraction prompt keeps the user's own request and names what could not be met (2026-12-27) |
| `component_versions.diet_groups` | `6a3ac3a0c04a` | `eaa3484f3cce` | the dietary lexicon: restrictions, plant milks, ambiguity suppressors (2026-12-27) |
| `component_versions.avoid_groups` | `620a2cce3c79` | `8961cfcaf7f5` | the same lexicon change |
| `component_versions.cuisine_regions` | none | `e3d5fee085cf` | new: the region layer over the cuisine families (2026-12-27); `cuisine_families` itself did not change |

Only `data_versions.recipe_corpus` fails the gate (a data hash, under `--strict-data`); the other four are reported as notes. So the
matcher gate is **red until the baseline is re-recorded**, and a re-record is one full scorecard (all five dimensions, about
1 h 46 min and 467,000 tokens at the current rate limit) from a clean tree with the clock pinned, recording the scores and every
provenance hash together, as above. None of the work since 2026-12-26 on container sizes, deduction, units or the grocery list is in
a provenance hash (it is code logic, like the water change before it), so it moves no recorded score, but the scorecard no longer
describes the code that is running. The Dimension 2, 4 and 5 figures above are the 2026-12-26 measurements; they have not been
repeated on the current code.

The run that produces the re-record ends red at its last step on purpose: the gate compares the new scorecard with the old baseline and
the hashes differ. The scorecard is still uploaded, and `eval.compare --update` is run by hand on it. See `docs/CI.md`, "The regression
gate".

## Checkpoints, and why a crashed run is not resumed or merged (2027-01-01)

A full run on 2026-12-31 to 2027-01-01 completed Dimensions 1 to 4 over about 1 h 34 min, then failed while starting
Dimension 5 (`pantry_manager` raised `sqlite3.OperationalError: disk I/O error` and the client gave up after 15 s), and
nothing had been saved: the scorecard is written only at the end, and that error was not one the runner caught.

What changed (additive; nothing that is scored, and no provenance value, was touched):

- After every dimension that completes, `run_eval` rewrites `eval/results/checkpoint_<start>.json`: the completed
  dimensions in full, the pinned clock, the pantry snapshot, and the git commit with its dirty flag and diff hash as they were
  when that dimension finished. Written through a temporary file and renamed, so a crash cannot leave half of one.
- Any other exception in a dimension now ends the run as an ABORTED scorecard (`aborted: true`, `abort_reason` naming the
  error and how many dimensions had completed) holding the dimensions that did complete, as the infrastructure circuit
  breaker already did. The process exits with 3, as for the breaker.

**Neither is valid for a baseline re-record, and a full clean run is still required.** There is no resume (a restart
begins at Dimension 1), and merging dimensions from two runs would record one set of provenance hashes for numbers
produced under different conditions: the pinned clock, the pantry state the run started from, the code and data, and the rate-limit
position are properties of one process. The checkpoint's per-dimension git hash exists so that a reader can see
whether the code changed between dimensions, but even identical hashes would not make two separate processes one run, and
`eval.compare --update` refuses an aborted scorecard outright. The checkpoint's use is evidence: what completed, and what it scored.
