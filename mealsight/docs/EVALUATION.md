# MealSight evaluation: the standing record

Written for engineers who maintain MealSight and need to know what the evaluation suite measures, how far to trust
it, what it currently says, and where it is weak. It is the summary; per-run detail and the running history of
corrections live in [`backend/eval/README.md`](../backend/eval/README.md), and every run's full machine-readable
result is in `backend/eval/results/`.

**Current result (recorded 2026-12-26 from run_1798341095: commit `c18b625`, clean tree, clock pinned to 16:00, no unmeasured cases): overall FAIL.**
Four of the five dimensions pass; Dimension 4 is two entries over the same 15 cases and both pass. Dimension 1 (ingredient
recognition from photos) fails at 0.548 against its 0.60 threshold, and that failure is understood (see below). Every score and
every provenance hash in the committed baseline comes from that one scorecard (section 3b). Section 3 is the original run and
section 3a the 2026-12-11 re-baseline, both kept as the historical record.

| # | Dimension | Cases | Score | Threshold | Tolerance | Result |
|---|---|---|---|---|---|---|
| 1 | Ingredient recognition | 30 photos | 0.548 (F1) | 0.60 | 0.035 | **FAIL** (known; inside its tolerance) |
| 2 | Constraint satisfaction | 55 | 1.000 | 1.00 (hard), 0.50 (soft) | 0.02 (one case) | PASS |
| 3 | Match accuracy | 32 | 1.000 | 1.00 | 0 | PASS |
| 4 | Freshness: mechanics (no model call) | 15 | 1.000 | 1.00 | 0 | PASS (new) |
| 4 | Freshness: end-to-end outcome | 15 | 1.000 | 0.80 | 0 | PASS |
| 5 | Personalization | 20 | 1.000 | 0.80 | 0.06 | PASS |

Total for the recorded run: 120 "calls" as the harness counts them (30 photos, then one per pipeline run for Dimensions 2, 4
and 5: 55, 15 and 20; the mechanics half makes none), 466,559 tokens, 6,333 s of dimension wall-clock (1 h 46 min). Each
pipeline run makes two provider calls (extraction, then the final choice), so the real provider-call total is about 210
(30 + 2 x 55 + 2 x 15 + 2 x 20, less any run that refuses before the final choice). The original combined run (section 3) was 118
calls, 425,642 tokens and 680 s, made under the old, faster allowance (section 7a).

---

## 1. What each dimension measures, and why

**Dimension 1: ingredient recognition.** From a photo of a fridge or pantry, does the vision step name what is actually
there? Scored as F1 (precision and recall, visibility-adjusted recall) against hand-labelled ground truth for 30 photos,
using a matcher that is deliberately strict about look-alikes (a scallion is not an onion, sweet potato is not
potato). Everything downstream depends on this: a recipe cannot be matched against a pantry the system misread.

**Dimension 2: constraint satisfaction.** Does the system ever recommend something that breaks what the user asked
for? 55 natural-language requests run through the real pipeline: dietary restrictions (alone and stacked), cook-time
limits, servings, avoid-ingredient and avoid-dish lists, cuisine preference, and requests that should be honestly
refused. Hard constraints (dietary, time, servings, avoid lists) are binary with no partial credit and a threshold of
1.0, because a dietary violation is a real harm rather than a quality miss. Cuisine preference is soft and scored
separately (threshold 0.50) on the cases where a hit was possible with this pantry. A satisfiable request that is
wrongly refused fails its case; a correct refusal passes. Whether a recommendation honours a dietary restriction is decided
from its **ingredients**, with the scorer's own word list, not from the corpus tags the filter used (section 2).

**Dimension 3: match accuracy.** When the matcher reports a score, is it right? 32 hand-derived cases check the
numeric score and the per-ingredient classification (matched / substitutable / partial / missing) **separately**: a score
that lands right while two ingredients are misclassified fails. It covers exact and synonym matches, specificity in both
directions (chicken thighs for "chicken"; generic chicken for "chicken breast"), protected terms that must not collapse
(sweet potato, cream cheese, green/spring onion, hot sauce), substitutions including one rejected on dietary grounds,
critical-missing forcing `can_cook` false, long-expired pantry items excluded, avoid-list exclusion, and optional-only
gaps. No model calls.

**Dimension 4: freshness prioritization.** When an ingredient is near expiry, does the recommendation use it? An
expiring item that no cookable recipe uses is not a failure; a far better match correctly beating a marginal recipe that
uses the item is not a failure. Only "a cookable recipe that used it was possible, and the system neither used it nor was
correctly out-scored" fails. Items past the 2-day grace window are waste and must not be reported as opportunities. An item
past its date but inside the window is still usable and still reported, but it earns no credit: expired food earns nothing. The
dimension is two entries over the same 15 cases, a mechanics entry that makes no model call and the end-to-end outcome (section 2).

**Dimension 5: personalization.** After a profile is seeded, do recommendations align with it? Learned cuisine
preferences, disliked ingredients, a stored protein preference, household size driving servings, preferred cook time as a
soft default, repetition avoidance against recent meals, and (added after the first runs) saved dietary restrictions.

---

## 2. Methodology

**Expectations are hand-derived, not generated by running the system.** For Dimension 3 every expected classification and
score was worked out by hand from the recipe's real ingredient rows, the full synonym and substitution tables, and the
matcher's documented rules, before the matcher was run on the case (the case file's hash was recorded before the first
run, and a test applies the documented formula to each case's own expected buckets to catch arithmetic slips). Dimensions
4 and 5 derive their expectations from the documented ranking terms; `eval/analysis.py` holds a separate copy of
those weights, and its freshness rule is written from what freshness SHOULD do (expired food earns nothing, credit grows as the
date nears, more expiring items earn more) with nothing imported from `mealsight.matching`, so the evaluation is an independent
check on the ranking rather than a mirror of it. Each case also states
its derivation. Where an expectation rests on what an ingredient means rather than on a documented rule it is marked
`basis="intent"` and reported separately.

**Fairness to the system.** The suite computes what was possible before judging what was done: it runs the matcher over
the whole 250-recipe corpus for each pantry to find the cookable recipes (Dimensions 4 and 5), and a case whose own design
does not produce the situation it claims is reported as a *case defect*, never as a system failure (this caught real
mistakes in the suite itself, listed in the eval README).

**Isolation.** Dimensions 4 and 5 put the system in an exact state per case. They run against throwaway pantry and profile
SQLite files in a temp directory (the three MCP servers are pointed at them through `MCPClientManager(env=...)`), recreated
from the real schema before every case and asserted to hold zero rows. Seeded state is read back through the servers' own
read functions and compared with what the case asked for. The real pantry, user and recipe databases are content-hashed
(every table's rows, so a WAL checkpoint does not raise a false alarm) before and after each dimension and must be
unchanged. Dimensions 1 and 2 run against the real seeded demo pantry (`scripts/reset_demo_pantry.py`, fixture
`a22be828984b`, 90 rows; the original run used `756090ab287f`, 64 rows, see sections 3 and 6),
reset before each full run.

**Mutation checks.** To confirm the Dimension 3 cases exercise the paths they claim, the matcher was mutated in thirteen ways
(no protected terms, weight 1.0 for substitutes, ignoring dietary restrictions, no critical penalty, longer grace, a higher
threshold, no specificity, no synonyms, avoid filter off, can_cook ignoring critical, and others) and each mutation had to
make cases fail. One did not (removing the protected-term list changed nothing), which exposed a weak case; it was replaced.

**Scorer verification.** Every scorer has known-answer fixture tests (a dietary violation fails; a correct refusal
passes; a score right with a misclassified ingredient fails; and so on). 3,900 backend tests and 825 frontend tests (counted 2026-12-31) cover the system and the suite.

**Provenance.** Every scorecard records: model ids; hashes of the three prompts; hashes of the lexicons and rule sets in
code (diet groups, dietary vocabulary, protein lexicon, cuisine families, avoid groups, restriction-detection patterns,
matcher normalization, matcher thresholds, ranking weights); hashes of the reference data read at run time (recipe corpus,
synonym, substitution and nutrition tables); the pantry fixture and a hash of its content; the git commit, whether the
tree was dirty, and a hash of the diff, and the clock the run was pinned to (`eval_clock`). **Scores and hashes are
re-recorded together, in one operation, from one scorecard, never hashes alone:** refreshing only the hashes would certify that
scores measured on the old data describe the new. **Limit:** the component hashes cover lexicons, prompts and data, not code
*logic*. A change to how `match_rank` uses a lexicon moves only the git diff hash.

**Thresholds** were fixed before the first run of each dimension and have not been adjusted: 1.0 for Dimensions 2 (hard)
and 3, 0.50 for the soft cuisine score, 0.60 for Dimension 1, and 0.80 for Dimensions 4 (outcome) and 5; the Dimension 4 mechanics entry is 1.0.

**Dimension 2 verifies by ingredient, not by tag.** For the five restrictions the corpus carries a tag for (vegetarian, vegan,
dairy-free, gluten-free, nut-free), Dimension 2 used to confirm a recommendation by checking the recipe's corpus TAGS, the same
tags the system's filter had just used. A check that reads the answer the filter used cannot disagree with it: it would have
scored 1.000 with every tag in the corpus wrong. It now checks the recipe's INGREDIENTS against the scorer's own word list in
`eval/dimension2.py`, deliberately not imported from `mealsight.matching` (a test asserts that the module imports nothing from
there but the cuisine table). **Evidence the check can fail:** run over the corpus as it stood before the tags were unified (built
from the committed snapshot with the seeder as it was before `afab011`), the ingredient check flags **45 tag/ingredient
contradictions across 36 recipes** (17 gluten-free, 16 vegetarian, 7 vegan, 3 dairy-free, 2 nut-free; gluten-free on Lasagne,
nut-free on a recipe containing hazelnuts). The old tag check flagged none, because it compared tags with tags. On the current
corpus the ingredient check flags none. **The two word lists are structurally independent, but both were written in one session.
They agree on every tagged recipe, which also means neither knows what the author didn't think of.** When the lexicon learns a new
ingredient, add it to the scorer's list by hand, after thinking about it separately. Dimension 5 has the same weakness for these
five restrictions and it is not yet fixed (section 5).

**The clock.** `get_context_signals` read the wall clock and derived a meal type: 15:00-16:59 is "snack", which includes desserts;
from 17:00 it is "dinner", which excludes them (main and side dishes only). The meal type decides which recipes are searched at
all. Dimension 4's cases were written for the snack window (their expiring-item recipes are desserts), so on identical code,
databases and commit the dimension scored **15/15 for a run that started at 16:20 and 12/15 for one that started at 18:01**
(d4_02, d4_06 and d4_13 failed; a trace of those three cases gave the same ranking and prompt before the model call in 12 of 12
attempts). CI fires at arbitrary times, so the suite was never reproducible. Every service a run starts is now told it is 16:00:
`eval/clock.py` sets `MEALSIGHT_NOW`, an override in `get_context_signals` that does nothing unless it is set, a deliberate
testability seam; the scorecard records it as `eval_clock`, and scores recorded before it are not comparable with scores after.
Consequences: **freshness behaviour at dinner hours is untested** (the cases were authored for the snack window; KNOWN_ISSUES
#15 is the product gap that hour exposes); **Dimensions 2 and 5 are not established as clock-independent**: both have only ever
run in the lunch and snack windows (the recorded run, and the earlier full run between 15:25 and 16:55), and no case defect
appeared in either when the clock was pinned. Dimension 4's historical spread (0.733 to 1.000) is explained by the clock only in
part: the dinner-hour runs scored 0.733 and 0.800, but d4_13 also failed in snack-hour runs (section 5).

**Dimension 4 is two entries over the same 15 cases.** `dimension4_freshness_mechanics` runs the real pipeline with the
extraction and reasoning model calls replaced by fixed stubs (the reasoning stub declines to choose and the node takes its own
top-cookable rule), so nothing in it is stochastic. It checks the expiring and waste lists, every freshness flag against an
independent rule, and the ranking order, and it must be exact: threshold 1.0, tolerance 0. `dimension4_freshness_prioritization`
(the name is kept) is the end-to-end outcome with the real model: threshold 0.80, tolerance 0.067 (one case of 15; one flake passes, two fail,
per-case results are still reported; see the baseline's reason, 2027-01-01). They are separate because one entry
mixed a check that can be exact with one that depends on a model, and a band wide enough for the second made the first
meaningless. With the clock pinned the outcome did not move in the runs made (1.000, 0.933, 1.000, then 1.000 in the recorded
run), and the one 0.933 was a provider 429, not a model decision (next paragraph). That stopped being true on 2027-01-01: d4_03 failed in a full run and passed three of three
repeats on an identical ranking at temperature 0, which is why the outcome half now has a tolerance. Either half runs alone:
`python -m eval dimension4_mechanics` or `dimension4_outcome`.

**A case that ends in a provider error is unmeasured, not failed.** If a provider call fails after its retries (HTTP 429 on every
attempt, a 5xx, a rejected key) the case says nothing about the system. Until 2026-12-26 it was scored as a failure: a Mistral 429
on d4_01's extraction call became "failed to prioritize" and took Dimension 4 to 0.933. Such a case is now left out of the score,
listed under `unmeasured_cases`, and the score is over the measured cases; if more than 2 cases in a dimension are unmeasured the
dimension fails (`run_valid` false, an invariant of the baseline), because a score over a fraction of the cases is not a score.
This applies to Dimensions 2, 4 and 5. Dimension 1 still scores a failed call as zero. The circuit breaker, which aborts a run
when half or more of its provider calls fail, is unchanged.

---

## 3. Original results (run_1794032750)

This is the first full run, kept as the historical record. It was measured on the original corpus and 64-row pantry; the
current numbers are in section 3b. **Its wall-clock figures (680 s, "11 to 17 minutes") are from the old, faster allowance; a full run now takes 1 h 46 min.**

Single pass of all five dimensions, 2026-11-07, commit `b200bbb6` with a dirty working tree (diff hash `ccaedf3d5472`),
`ministral-8b-2512` for vision, reasoning and extraction.

| Dimension | Score | Threshold | Result | Cases | Calls | Tokens | Wall-clock |
|---|---|---|---|---|---|---|---|
| 1 ingredient recognition | 0.488 | 0.60 | FAIL | 30 | 30 | 95,546 | 188.1 s |
| 2 constraint satisfaction | 1.000 | 1.00 | PASS | 55 | 55 | 205,683 | 158.1 s |
| 3 match accuracy | 1.000 | 1.00 | PASS | 32 | 0 | 0 | 0.0 s |
| 4 freshness prioritization | 0.933 | 0.80 | PASS | 15 | 15 | 56,491 | 156.1 s |
| 5 personalization | 1.000 | 0.80 | PASS | 18 | 18 | 67,922 | 177.7 s |
| **Overall** | | | **FAIL** | 150 | 118 | 425,642 | 680.0 s |

Details behind the numbers:

- **Dimension 1:** precision 0.545, visibility-adjusted recall 0.444, F1 0.488 (raw F1 0.487).
- **Dimension 2:** 55/55, 0 hard violations, 4 correct refusals (d2_12, d2_15, d2_30, d2_54), no satisfiable request wrongly
  refused. Soft cuisine score 1.000 over the 9 cases where a hit was possible with this pantry (6 unattainable cuisines were
  honest misses, none refused); pooled over all 15 cuisine cases it is 0.60. Protein preference is not measured here.
- **Dimension 3:** 32/32, score accuracy, classification accuracy, `can_cook` accuracy and exclusion accuracy all 1.00.
- **Dimension 4:** 14/15, the same case (d4_13) failing in every post-fix run; three runs gave 14/15, 14/15, 14/15. Freshness-flag
  accuracy is 100% (55 checks). 11 cases had a real opportunity; 10 of those passed.
- **Dimension 5:** 18/18. The system's own ranking matched the hand-computed ranking for 14 of 14 ranking-checked cases, so
  none of the passes came from tie-breaking.

**Wall-clock is reported as measured, not retried.** The API was noticeably faster in this pass than in the previous
combined run (run_1794000391 took about 999 s; this took 680 s, with Dimension 1 at 188 s against 429 s). Latency on the free
tier varies run to run, and during development individual evaluation runs stalled for tens of minutes on a single model call.
That was the range under the old allowance. **At the provider's current 2 requests a minute a full run takes 1 h 46 min (section 3b).**

**What moved since run_1794000391, and why.**

| Dimension | Then | Now | Why |
|---|---|---|---|
| 1 | 0.489 | 0.488 | No change in code or prompt: model nondeterminism (the earlier baselines were 0.485 and 0.492). |
| 2 | 1.000 (55) | 1.000 (55) | Unchanged. |
| 3 | 1.000 (32) | 1.000 (32) | Unchanged. |
| 4 | 0.933 | 0.933 | Same score and the same failing case. What changed is the mechanism: the freshness flag now honours specificity, so flag accuracy moved from 98.2% to 100% (the expiring chicken thigh now counts for a recipe line "chicken"). |
| 5 | 0.733 (15 cases) | 1.000 (18 cases) | Four failures fixed by code: learned cuisine preferences now apply (d5_01, d5_03), stored dislikes are enforced (d5_06), a stored protein preference is reachable (d5_07). Three cases were added for saved restrictions and the dislike fallback (d5_16 to d5_18) and pass. |

The provenance hashes are **identical** to run_1794000391's. That is correct and worth stating: the changes since then
(profile restrictions and dislikes, cuisine key handling, protein merge, the freshness comparison) are code logic, which the
hashes do not cover; only the git diff hash moved (`af16db0cc53a` to `ccaedf3d5472`). The synonym additions (garlic clove,
stock cube, and others) changed `ingredient_synonyms` (`afd7b769defb` to `7b33e1297cb5`) in earlier runs and are already
reflected in both.

### Provenance block

```
prompt_versions:    vision_perception_prompt 29437d278060 | reasoning_prompt 9dba200a64ef | extraction_prompt 5ab13971be57
component_versions: diet_groups 2b2536c5ce6c | dietary_vocabulary 810ae50068a4 | protein_lexicon 411e56fc683f
                    cuisine_families 3fd7ca3faa74 | avoid_groups ce4fbf73ce94
                    restriction_backstop_patterns 70c8a0f535df | matcher_normalization bdbd9df24021
                    matcher_thresholds 806f0633de51 | ranking_weights 32fdb421c1d2
data_versions:      recipe_corpus e10cdd72f5a0 | ingredient_synonyms 7b33e1297cb5
                    substitutions feae021fe1d7 | nutrition_reference 270062fe3c2e
pantry:             demo_pantry.json, fixture sha256 756090ab287f, 64 rows, content hash c975c014058a
models:             vision / reasoning / extraction: ministral-8b-2512
git:                b200bbb632335be6abd6468916937875cef7921f, dirty, diff sha256 ccaedf3d5472
```

---

## 3a. The 2026-12-11 re-baseline (superseded by section 3b)

The scores below were the committed baseline until 2026-12-26. They are kept because they explain how each number was reached.

Three things changed after run_1794032750: the recipe corpus was deduplicated, `can_cook` gained the one-third gap rule,
and the demo pantry gained its `kitchen_basics` section. All five dimensions have now been re-measured on the changed system
and the committed baseline describes it (`eval/baseline/baseline.json`; each dimension records the run and data it was
measured on under `measured_in`).

| Dimension | Score | Run | Measured on |
|---|---|---|---|
| 1 ingredient recognition | 0.542 (was 0.462, 0.488 before that) | run_1797135131 (Dimension 1 only) | corpus `98dc361f9ff2`, vision prompt `a96e7508167c`, matcher `fcdc0646822e`; read the real pantry database for its shelf-life table only (24 rows, content `97ba18a74c55`) |
| 2 constraint satisfaction | 1.000 (55/55) | run_1797042539 | as above |
| 3 match accuracy | 1.000 (32/32) | run_1797042539 | as above |
| 4 freshness prioritization | 0.933 (14/15) | run_1797045392 (Dimension 4 only) | as above |
| 5 personalization | 1.000 (20/20) | run_1797091245 | as above, plus per-recipe rating feedback (`ranking_weights` `88efd6a108e6`) |

- **Dimension 1 moved 0.462 to 0.542 on 2026-12-12, and this time something it reads DID change.** A real-device test (a phone
  photo of a real fridge: 15 of 24 items landed in "other" with the 7-day default) found vision fusing brand and packaging into
  names ("mayonnaise hellmann s", "yogurt blue lid"). The fixes were a vision prompt change (`29437d278060` to `a96e7508167c`:
  name the food, not the brand; quantity is how many are present, never label text) and post-processing: brand-suffix stripping,
  stranded "or/and/with" removal in `normalize_ingredient`, a label-text unit guard, hedged-name handling and new category
  entries. Precision rose 0.514 to 0.647 and adjusted recall 0.421 to 0.470 (run_1797135131). **The prompt and the
  post-processing were measured together in one run and were not separated, and the improvement was found by real-device
  testing, not by this corpus: the benchmark photos carry no brand labels.** One run only, so the 0.035 tolerance is not yet
  re-validated for the new prompt. Dimension 1 stays known-failing against its unchanged 0.60 threshold.
  **Dimensions 2-5 were not re-run, and are not affected:** none of them passes an image, so the vision prompt never reaches them
  (their reasoning and extraction prompt hashes are identical in both runs); Dimension 3 was re-run on the new code and scored
  1.000 (run_1797135400, no model calls); the normalizer change altered no string any dimension feeds (the only difference
  across 1,321 strings from every case file, the recipe corpus and the pantry fixture was a prose explanation); the new category
  entries are never read by matching, ranking or the agent. One provenance gap: the `matcher_normalization` hash does not cover
  the new connector set, so it did not move although the normalizer did.
- **Dimension 1 moved 0.488 to 0.462 (the 2026-12-11 re-baseline) although nothing it reads changed.** It scores the vision model's output against the
  ground-truth CSV. Its inputs are the 30 photos, the vision prompt (`29437d278060`), the model (`ministral-8b-2512`) and
  the synonym table (`7b33e1297cb5`, used to canonicalise names) and the shelf-life table (a category label, not scored).
  Every one of those is byte-identical to the 2026-11-07 runs; it does not read the recipe corpus or the pantry. The only
  commit to the code it calls since then (`bbc28d6`) touched the rate limiter, retry and a heartbeat, not the request.
  Both runs had 30/30 photos answered with no errors; 460 against 462 items were predicted, and per-photo F1 moved on 27 of
  30 photos (from -0.13 to +0.15). That is nondeterminism, and the earlier "band" understated it: the five earlier runs
  (0.485 to 0.492) were all taken within one session, and this one was five weeks later. The full observed spread is now
  0.031, not 0.007. A provider-side change to the model is possible and cannot be ruled out from here.
- **The gate's old tolerance would have failed 0.462.** It was 0.010, and 0.4882 - 0.010 = 0.4782, because it was sized
  from five runs in a single session. It was widened to **0.035** on 2026-12-11, against the observed spread of 0.031. The
  baseline then recorded 0.4615 (it recorded 0.5423 after 2026-12-12 and records 0.5478 since 2026-12-26, so a run now fails below 0.5128). A provider-side
  change to `ministral-8b-2512` between the two sessions cannot be ruled out, so the baseline may need to move again.
- **Dimension 2:** 55/55, 0 violations, one correct refusal (d2_15; the other three earlier refusals became satisfiable on
  the enriched pantry, section 6). Soft cuisine score 1.000 over the 10 cases where a hit was possible (5 unattainable
  cuisines were honest misses, none refused); pooled over all 15 cuisine cases it is 0.667.
- **Dimension 4:** run_1797042539 scored 0.733 with three **case defects** (d4_07, d4_09, d4_15), not three system failures.
  Each case had been designed around a recipe that was cookable at a bare 0.5 match; the one-third gap rule made that recipe
  uncookable, so the case no longer contained the situation it was written for (a cookable recipe that uses the expiring
  item). Each was re-derived by hand and corrected by adding the minimum pantry items that make the intended recipe
  cookable again (d4_07 +beef, d4_09 +mushroom and nutmeg, d4_15 +garlic and pork); `cases4.py` CORRECTIONS keeps the original
  pantry, the new one, the date and the reason. The corrected set scored **0.933 (14/15)**, above the 0.80 threshold,
  with the same single failure as before (d4_13, the reasoning step overriding a correct freshness ranking). Freshness-flag
  accuracy 100% over 31 checks; 11 cases had a real opportunity and 10 passed.
- **Dimension 5:** 20/20; ranking matched the hand count in 15 of 15 ranking-checked cases. Two cases were added on
  2026-12-12 for per-recipe rating feedback, a ranking term no earlier case exercised: d5_19 (the Carbonara/Salmon pair
  that ties at 0.825, with Carbonara rated 1 star once: it must lose, 0.725 against 0.825) and d5_20 (Carbonara is the only
  cookable recipe and is rated 1 star: it must still be recommended, and the Taste row must say the rating lowered it and
  why it stayed). Both passed; d5_20's Taste row read "You rated this recipe 1/5. That lowered its ranking, but no other
  recipe among the 10 considered can be cooked right now, so it is still recommended." The new term changes the
  `ranking_weights` hash (`32fdb421c1d2` to `88efd6a108e6`); the gate notes it and does not fail on it. Dimensions 2 and 4
  were measured before the term existed; with no ratings it adds exactly 0, so they are unaffected, but they were not
  re-run.
- **Why two runs.** The Dimension 4 result in run_1797042539 was invalid (the case defects), so the baseline takes Dimension 4
  from a Dimension-4-only run made after the correction. Both runs were on the same fixture and corpus hashes.

---

## 3b. Current results (recorded 2026-12-26)

One run, one scorecard: **run_1798341095**, commit `c18b625`, clean tree (diff hash `e3b0c44298fc`, the hash of nothing), clock pinned to
16:00, no unmeasured cases, the real pantry, user and recipe databases hashed before and after and unchanged. The baseline's
scores and all its provenance hashes were re-recorded from it in one operation.

| Dimension | Score | Detail | Tokens | Wall-clock |
|---|---|---|---|---|
| 1 ingredient recognition | 0.548 (0.5423 before) | precision 0.651, adjusted recall 0.475; 30/30 photos answered | 101,159 | 878.6 s |
| 2 constraint satisfaction | 1.000 (55/55) | 0 violations, 1 correct refusal (d2_15), none wrongly refused; soft cuisine 1.000 over the 10 cases its labels called attainable when scored (11 once d2_28's label was corrected on 2026-12-26, re-scored from this run's per-case data), 0.733 pooled over all 15 either way | 227,995 | 3,270.1 s |
| 3 match accuracy | 1.000 (32/32) | all four accuracies 1.00 | 0 | 0.1 s |
| 4 freshness, mechanics | 1.000 (15/15) | 45/45 freshness flags agree with the independent rule; no case defects | 0 | 105.8 s |
| 4 freshness, outcome | 1.000 (15/15) | 10 cases with a real opportunity, all 10 passed; same 45/45 flags | 58,827 | 878.1 s |
| 5 personalization | 1.000 (20/20) | ranking matched the hand count in 15 of 15 ranking-checked cases; no pass without scoring support | 78,578 | 1,199.9 s |

- **Dimension 1 moved 0.5423 to 0.5478 with nothing it reads changed** (vision prompt `a96e7508167c`, model `ministral-8b-2512`,
  synonym table `7b33e1297cb5` and the photos are all identical to run_1797135131). That is inside the 0.035 tolerance and the
  size of the model nondeterminism section 3a describes; two runs on this prompt do not yet justify narrowing the tolerance. It
  stays known-failing against its unchanged 0.60 threshold.
- **Four provenance hashes moved since 3a**, and the recorded scores were measured on the new values: `diet_groups`
  (`2b2536c5ce6c` to `6a3ac3a0c04a`) and `avoid_groups` (`ce4fbf73ce94` to `620a2cce3c79`) when tags and the enforcement lexicon
  became one definition; `recipe_corpus` (`98dc361f9ff2` to `42f091e503d0`) when 45 tags on 36 recipes were corrected; and
  `ranking_weights` (`88efd6a108e6` to `f89bd382ceaf`) when the freshness bonus began to scale with urgency and stopped crediting
  expired food. Water and ice being treated as available (not shoppable) changes `can_cook` and the scores but is in none of
  the hashes (it is code logic, section 5): on the demo pantry 73 of 250 recipes are now cookable.
- **Dimension 4's cases changed in one place.** d4_06 (thyme 2 days past its date, vegetable stock 3 days past) now expects
  `no_opportunity`: the thyme is still reported and usable but earns nothing, which is also why the dimension reports 10
  opportunity cases and not 11. The original expectation is kept in `cases4.py` (`CORRECTIONS`). Before this the eval's own rule
  called food up to two days past its date still an opportunity and production did not, which showed as one freshness-flag
  disagreement (44 of 45 flags).
- **d4_13.** It failed in all 7 recorded Dimension 4 runs between 2026-11-06 (after the freshness-flag fix) and 2026-12-11 and in
  the 2026-12-26 dinner-hour re-run, and passed in all 5 runs since: the 16:20 full run, three pinned repeats and the recorded
  run. The cause of the change is not established, and no claim about a fix or about model variance is made here.
- **Tolerances.** Dimension 4 is now at 0 in both entries (one case lower is a regression). Dimensions 2 and 5 are unchanged
  (0.02 and 0.06, one case each), and Dimension 2's hard constraints are also gated by an invariant, `total_violations` 0.
- **Elapsed time.** A full run is about 1 h 46 min at the provider's 2 requests a minute, measured: the 55 text requests of
  Dimension 2 took 59.5 s each on average, the 15 of Dimension 4 58.5 s and the 20 of Dimension 5 60.0 s (two model calls each,
  about 30 s per call), and Dimension 1's 30 single-call photos 29.3 s.

---

## 3c. The evaluation's own rules (2026-12-31; a re-run is pending)

Three of the five dimensions were grading with the system's own output. Dimension 3 was clean (its expected answers are
written by hand) and Dimension 1's scorer shares only a synonym table.

| Dimension | What it asked the system | What it does now |
|---|---|---|
| 2 (found 2026-12-26) | Whether a recommendation satisfied a restriction, by asking whether it carried the tag the filter filtered on. It would have scored 1.000 with every tag wrong | Judges every restriction from the recipe's own ingredient list with the scorer's own word list (45 contradictions flagged on the old corpus) |
| 5, restrictions | The same question for vegetarian, vegan, dairy-free, gluten-free and nut-free. With every recipe tagged vegetarian it called all 250 aligned | Judges by ingredient: 99 aligned, 151 contradictions flagged. On the real corpus 96 vegetarian tags, 0 contradictions |
| 5, protein | Whether a recipe had the preferred protein, with the ranking's own `names_include_protein` | `eval/ownrules.has_protein`: the protein as an ingredient of its own, never a stock, sauce or seasoning |
| 4 | Whether a recipe uses an expiring item, with the system's normalizer, synonym table and specificity rules. It agreed with the system that "Unsalted Butter" is not butter | `eval/ownrules.uses_item`, written from intent (below) |

**What "uses the expiring item" means here.** A recipe uses a pantry item when one of its ingredient lines is that food as a
person reading both would say: the same food in other words ("Tomatoes" and "tomato", "scallion" and "spring onion"); a finer
line over a plainer item ("chicken thighs" over "chicken") or the reverse ("red onion" for an "onion"), because the item is
still what is being cooked; never a different food that shares a word (cream is not in "cream cheese", an onion is not a "green
onion", chicken is not in "chicken stock", butter is not in "peanut butter"); and a curing or processing word on one side only
makes a different product ("smoked salmon" is not salmon to cook, "dried apricots" are not apricots). Cookability still comes
from the matcher, which Dimensions 1 and 3 validate separately. The module imports nothing from `mealsight.matching`.

**How each was verified: by corruption.** The food check still answers "tomato" is in "Tomatoes" and "milk" is not in "Beef" when
the system's normalizer is replaced by one that returns "everything"; the protein check still rejects a beef recipe for a
chicken preference when the system's protein function always returns true. Swapping either back to the system's function fails
a test.

**Still shared, logged, not worth another run** (KNOWN_ISSUES #34): Dimension 2's soft cuisine (`cuisines_match`) and Dimension
1's synonym table.

**Found on the way, and what changed in the cases.**
- The shared scorer's vegetarian word list lacked prosciutto, pancetta, gammon, rabbit, pheasant, partridge, meatball, dripping,
  kidney and bone broth, so a recipe wrapped in prosciutto passed as vegetarian. Added, with a guard so kidney beans are not
  organs.
- Dimension 4's no-model stand-in returned an empty extraction answer, which the required `request_summary` marker rejects, so
  the mechanics run scored 0.067. Fixed.
- Dimension 3, which needs no API calls, was failing 4 of 32 cases (0.875) without anyone seeing it, because the comparison gate
  was already red on provenance: d3_14 and d3_23 (salt and oil are assumed on hand), d3_07 ("fries" is not "fry") and d3_27
  ("plain chocolate" is no longer "chocolate"). Each expectation was re-derived by hand and is annotated in `cases3.py`;
  Dimension 3 is 1.000 on 32 cases again.
- Dimension 4's mechanics run, once it could run at all, scored 0.933: d4_13 showed the independent rule saying Feteer Meshaltet
  uses the expiring butter and the system's freshness flag saying it does not ("Unsalted Butter" was not "butter"). That was a real
  production gap, and the modifier change (KNOWN_ISSUES #31) closed it. The same change made Feteer Meshaltet a 1.0 match from the
  staples alone, which outscored the designed winners of d4_08 and d4_09 and turned them into case defects (13 of 15). Their
  pantries were corrected in `cases4.py` (`CORRECTIONS`) and the derivations rewritten; the mechanics run is 15 of 15.
- The Dimension 5 case-design check, replayed offline under the new rules, shows 0 of 20 cases with a hand-aligned recipe that is
  not aligned or cookable.

**What will move in the next recorded scorecard, and why.** Provenance: `matcher_normalization` (the modifier lists, the new phrase
modifiers, the accent fold table, the not-plural list); `recipe_protein` and `assumed_available` (new components);
`recipe_corpus` (three duplicate butter lines merged; digest `2ff594d98f58`); the pantry content hash (88 rows, `943fc298df17`,
recorded as a third equivalent with its own row count); the extraction prompt (the required `request_summary`). Measured on all
250 recipes, old code and corpus against new, on the eval pantry: 10 match scores move, all up; one cookability flips (Salmon Eggs
Eggs Benedict); 78 of 250 cookable where there were 77.

## 4. Dimension 1's failure and its cause

Dimension 1 fails (0.488 at first, 0.462 in the 2026-12-11 re-baseline, 0.542 after the 2026-12-12 prompt change, 0.548 in the 2026-12-26 run, against 0.60) and the cause is not a regression in the code. The original model, `mistral-medium-2505`,
scored a mean F1 of 0.64 and the 0.60 threshold was set against it. Mistral **retired that model**, and the medium tier (and
every medium, small and magistral model) is **unavailable on this account's free plan** (0 requests per minute; see
[`VISION_FINDINGS.md`](VISION_FINDINGS.md)). The best reachable replacement is `ministral-8b-2512`, which
scores about 0.49 to 0.55 depending on the scorer. Two scorer corrections made since the 0.64 figure (a photo where the model
identifies nothing now counts as a zero, and a scallion no longer matches an onion) can only lower a score, so 0.64 and 0.49
are not like-for-like. A prompt comparison on the replacement model (photos 1 to 5, three repetitions, temperature 0) found
the production prompt no worse than two alternatives (0.540 against 0.478 and 0.536), so the gap is the model tier, not the
wording. The threshold has not been lowered to fit the new model: the dimension is failing honestly, and it stays that
way until a stronger vision model is reachable.

---

## 5. Known gaps

These are open, measured, and deliberately not hidden by the passing scores above.

1. **Dimension 4's d4_13 passes now and the cause of the change is not established.** It is the case where the reasoning step
   once overrode a correct freshness ranking (the ranking put Mince Pies, which uses the expiring butter, first and the model
   chose Pancakes, which does not); the same override produced two other failures earlier (d4_06, d4_09). It failed in all 7
   recorded runs between 2026-11-06 and 2026-12-11 and in the 2026-12-26 dinner-hour re-run, and passed in all 5 runs since. Nothing
   here says why. How far the final choice may depart from the ranking is still not decided.
   - **Dimension 5 read corpus tags for the five tag-backed restrictions**, the same tautology Dimension 2 had. Fixed 2026-12-31:
     it judges by ingredient now (section 3c).
   - **Dimensions 2 and 5 are not established as clock-independent, and freshness at dinner hours is untested** (section 2, "The
     clock"). At dinner hours an expiring ingredient whose only recipes are desserts is flagged and then matched to nothing, and the
     user is not told why (KNOWN_ISSUES #15).
2. **`cooking_skill` and `budget_sensitivity` have no code effect.** They reach the model only as a line of prompt text. The
   learned protein scores in `preference_scores` are stored but not read by ranking, and `cuisine_preference_data_points` is
   not consumed (shrinkage is applied when scores are stored).
3. **Nutritional restrictions are disclosed, not enforced.** `low-carb`, `keto`, `low-sodium` and `low-fat` (and `paleo`) are
   answered with an explicit "NOT ENFORCED" statement instead of a filter. Measured over the whole corpus, the nutrition
   estimates are not reliable enough to filter on (a baked-potato dish is estimated at 13 g of carbohydrate per serving, a
   tomato soup at 241 g, sodium runs from 6 to 33,192 mg per serving). `halal` and `kosher` are partial by design: pork,
   alcohol, shellfish and meat-with-dairy are excluded, and the answer says that slaughter and certification cannot be verified.
4. **Provenance hashes do not cover code logic** (above); a behavioural change to ranking shows only in the git diff hash. Treating
   water and ice as available is such a change: it moved no hash and took cookable recipes from 6 to 13 of 250 on the 80-row live
   pantry (73 of 250 on the demo pantry, re-measured 2026-12-29; 78 on 2026-12-31).
5. **Not covered by a dimension:** the multi-day meal planner (it received the same profile fixes and has unit tests but no
   scored cases), the `find_substitutions` tool (documented to ignore the user's diet), and the cook endpoint's use of the matcher.
6. **Operational quirk, no longer observed:** earlier runs did not exit by themselves after writing the scorecard (an open
   connection kept them alive). Observed clean on 2026-12-26: every evaluation process started that day (the two full runs, the
   repeated Dimension 4 runs and the Dimension 3 runs) exited by itself after writing its scorecard. If one hangs, stop it once
   "scorecard written" appears.

---

## 6. Caveats on the evidence

- **What each recorded score describes.** As of 2026-12-26 every recorded score describes the current system and comes from one
  scorecard (section 3b): corpus `42f091e503d0`, matcher thresholds `fcdc0646822e` (with the gap rule), the 90-row fixture
  `a22be828984b` (content `25a1ce931d91`), the clock pinned to 16:00. The scores in sections 3 and 3a describe earlier states and
  are kept as history only; do not compare a new run to them. A full re-measurement is about 210 provider calls and took 1 h 46 min
  at this key's 2 requests a minute; the CI workflow would need `min_rpm` lowered and its 30-minute step timeout raised.
- **The recipe corpus was deduplicated after the baseline was first recorded.** TheMealDB lists an ingredient once per
  use, so 62 of 250 recipes had lines naming one ingredient twice (109 lines in all); a single pantry item satisfied
  both and inflated the match score (a recipe with five of ten lines matched sat exactly on the 0.5 can-cook bar).
  Seeding now merges them (`merge_duplicate_ingredients`; the second use is kept as a note). The recipe corpus hash
  changed from `e10cdd72f5a0` to `98dc361f9ff2`, and Dimension 3 cases d3_24 and d3_26 were re-derived by hand for the
  merged lines.
- **`can_cook` gained a size-scaled gap rule.** Cookable now also requires that at most a third of a recipe's
  critical-and-important lines (rounded down, minimum 1) are missing; optional lines count toward neither side
  (reasoning at `settings.max_missing_required_share`). On the original 64-row fixture the cookable count went 23
  (9 vegetarian) before the rule to 9 (3 vegetarian) after it. None of Dimension 3's 27 cases that expect "can cook"
  changed, so its baseline was unchanged by the rule alone.
- **The demo pantry gained a hand-added `kitchen_basics` section** (26 items: eggs, garlic, lemon, rice, spaghetti,
  lentils and tinned beans, baking basics, three stocks, a few sauces, dried herbs and spices), because nine cookable
  recipes left little to demonstrate. They are what a typical kitchen holds, chosen by that principle and not to reach a
  number; a first draft of 31 items gave 72 cookable and was trimmed to 26 by dropping items that did not fit the
  principle (Worcestershire sauce, bread, powdered sugar, corn flour, fresh ginger), giving **68 cookable, 33 of them
  vegetarian** at the time (73 of 250 on 2026-12-26, after water and ice stopped being treated as shoppable). Eggs matter most: removing them from the 26 loses 26 recipes (38% of the cookable set), though adding
  only eggs to the old pantry unlocks 12; garlic loses 13, chicken stock 7, lemon 6, baking powder 6, ground ginger 5,
  bay leaf 5. 36 recipes carried a required "water" line the pantry cannot satisfy (KNOWN_ISSUES #4, resolved by #11).
  The photo items remain raw and uncurated; only the two hand-added sections were typed.
- **Dimension 2's hand labels were re-derived a third time on 2026-12-26** against the current corpus and the 90-row demo pantry
  (73 of 250 recipes cookable, not the 68 of the second round), with the scorer's own checks and no provider call: one label changed,
  d2_28's `cuisine_attainable` False to True (water and ice stopped being shoppable on 2026-12-21, which made Pizza Express
  Margherita cookable again), and the other 54 held in every view tried (whole corpus; the 16:00 snack-hour view the pinned clock
  gives; and with restriction-aware matching). The recorded run had itself flagged d2_28 under `soft_unattainable_unexpected_hits`.
  Re-scored from that run's per-case data (the method reproduces the recorded soft metrics exactly under the old labels), the soft
  headline is 1.000 over 11 attainable cases instead of 10; nothing the baseline gates moved.
- **Dimension 2's hand labels were re-derived against the new fixture (2026-12-11).** All 55 were re-derived from the
  pantry, the corpus and the matcher's cookability rule, using the scorer's own constraint checks, with no pipeline or
  model call. Six changed, recorded with old value, new value, date and reason in `eval/cases.py` (`CORRECTIONS`):
  d2_12 (15 minutes), d2_30 (vegan, dairy-free, no mushrooms, 30 minutes) and d2_54 (pescatarian, 15 minutes) went from
  "expect a refusal" to satisfiable; d2_28 (Italian vegetarian) went from cuisine attainable to unattainable (the gap rule
  makes Pizza Express Margherita uncookable); d2_39 (Chinese, 30 minutes) and d2_42 (Dutch) went from unattainable to
  attainable. Three that look stale are not: d2_15 still has no satisfier, and d2_38 (Japanese, gluten-free) and d2_40
  (Greek, vegetarian) stay unattainable because their cookable Japanese and Greek recipes break the other constraint. (An
  earlier version of this note said four cuisines had flipped; that ignored those cases' other constraints.) All 51
  cases that expect an answer remain satisfiable. Consequence: Dimension 2 now expects an honest refusal in one case
  (d2_15), not four. Data caveat: three of the new satisfiers rely on corpus defects (Escovitch Fish is tagged vegan, and
  the stored cook times for Big Mac, General Tsos Chicken and Escovitch Fish are 2, 4 and 8 minutes); see KNOWN_ISSUES #5.
- **The pantry fixture is a statement about one pantry.** In Dimension 2 about twenty of the thirty original
  recommendations came from the same six recipes. A pass says something about this pantry, not about pantries in general.
- **Dimension 2 was re-baselined after the fact.** Its first full run (run_1793926853) scored 20/30 with 0 violations and 10
  wrongly-refused requests. Three authored expectations (d2_10, d2_12, d2_30) were then found to be wrong against the pantry
  and were corrected, d2_06 (keto) changed by design when keto became a disclosed-but-unenforced restriction, and the pipeline
  changed too (profile cook time as a soft default, relaxation on "nothing cookable", ingredient-level restrictions). Each
  correction is verified, dated and documented in `eval/cases.py`, the original values are kept, and the first run's scorecard keeps the
  original expectations, but the move from 20/30 to 55/55 is not a blind result. Cases were also added after the first run
  (cuisine cases d2_31 to d2_43, restriction cases d2_44 to d2_55), each labelled attainable or not against the cookable list
  before it was run.
- **The vision benchmark and production use different prompts.** The benchmark behind the model choice used a pipe-delimited
  output format; production uses a JSON-extended variant of the same prompt. The two have not been compared directly, so the
  headline Dimension 1 figure measures a near neighbour of what ships (this is also noted in `eval/README.md`).
- **The final recommendation is a language-model choice**, so Dimensions 4 (outcome) and 5 can carry run-to-run variance. With
  the clock pinned the Dimension 4 outcome gave 1.000, 0.933, 1.000 and 1.000 in four runs, and the 0.933 was a provider 429 on one
  case's extraction call, now an unmeasured case. Earlier Dimension 4 results varied ({d4_06, d4_09} failing, then {d4_13}) in
  runs made at different hours and before fixes, so they cannot be separated into clock and model. Dimension 5 once passed d5_02
  and d5_08 by tie-breaking (now reported as `passed_without_scoring_support`, which is empty in the recorded run).
- **Small samples.** 15 to 55 cases per dimension; a single case moves Dimension 4 by 0.067 (the outcome half tolerates exactly one flaky case; the mechanics half, with no model call, tolerates none).
- **Some expectations rest on intent, not rules** (`basis="intent"` in Dimension 3: a garlic clove is garlic, a stock cube is stock).
  They are reported separately.
- **The suite tests one model on the free plan.** Results say nothing about a larger model.

---

## 7. Bugs the suite found

This is the strongest argument for having built it. Each was invisible to the existing unit tests, because the code involved
was individually correct and simply never called correctly, or called with the wrong data.

| Bug | Found by | Effect |
|---|---|---|
| **Avoid lists were unenforced.** `avoid_ingredients` and `avoid_dishes` reached the single-request pipeline only as prompt text; whether a nut dish was recommended to a nut-free request depended on the model obeying. | Dimension 2 | A nut allergy expressed as an avoid list excluded nothing in code. Now enforced by a whole-word matcher with allergen groups (nut, shellfish, dairy). |
| **`match_rank` discarded dietary restrictions.** The matcher refuses a substitute that breaks a restriction, but only if told the restriction; `match_rank` never passed it. | Dimension 3 | A dairy-free user with Greek yogurt in the pantry was offered it as a mayonnaise substitute. Now passed, including avoid lists and ingredient-enforced restrictions. |
| **Untagged restrictions were dead filters.** 12 of the 17 restrictions in the extraction vocabulary have no corpus tag, yet each was sent to search as a hard tag filter. | Dimension 2 audit | Any request carrying one (peanut-free, pescatarian, halal ...) matched zero recipes and was refused instead of protected. Now enforced against ingredient lists, or disclosed as not enforced. |
| **Profile restrictions were ignored entirely.** Saved `dietary_restrictions` were stored correctly and never merged into the request. | Dimension 5 probe | A profile with `vegetarian` got a salmon dish; a saved nut allergy would have been dropped the same way. Now unioned with the request and treated identically. |
| **Cuisine learning was dead in production.** `_cuisine_score` looked up the lower-cased cuisine against profile keys that keep their logged capitalization (`{'Italian': 0.885}` scored 0.5). | Dimension 5 | Learned cuisine preferences never affected a ranking outside tests. Fixed where scores are stored and read, using the cuisine families. |
| **Nutrition was about 4x too high.** Per-serving values were the base-recipe totals divided by the requested servings without first scaling to them, so one serving of a four-serving recipe reported roughly four times the real per-serving figure. | The evaluation work (recorded by the project owner; the mechanism is confirmed in the code change) | Corrected in `recipe_engine/nutrition.py` (scale to the requested servings, then divide); per-serving values no longer depend on how many servings were asked for. |
| **Garlic clove did not match garlic.** The matcher treated "garlic clove" as a different ingredient from "garlic". | Dimension 3 | 25 of 250 recipes (10%) under-scored a pantry that held garlic. Now a synonym; the spice "cloves" is untouched. |
| **Stock cube did not match stock (either direction).** | Dimension 3 | A pantry with stock cubes could not cook a recipe needing chicken stock (a critical ingredient), so `can_cook` was false. Now synonyms for the chicken and vegetable stock cubes. |
| **45 dietary tags on 36 recipes contradicted their own ingredients.** The tag generator had its own blocklist, separate from the lexicon that enforces the restriction. Dimension 2 checked the tags, so it could not see it. | The Dimension 2 rewrite (verify by ingredient) | Gluten-free on Lasagne, nut-free on a recipe containing hazelnuts, fish and oxtail tagged vegetarian: a user relying on a tag would have been served a recipe that broke the restriction. Tags now come from the enforcement lexicon, one definition. |
| **The freshness bonus paid full credit for food that had already expired.** | Dimension 4 (the eval's rule and production's disagreed) | 28 recipes on the live pantry earned the bonus for that reason alone. Expired food now earns nothing, and the credit scales with urgency. |
| **The evaluation's score depended on the hour it ran.** The pipeline reads the clock and the meal type decides which recipes are searched. | Dimension 4 (15/15 then 12/15 on identical code) | The suite was not reproducible and CI fires at arbitrary times. The clock is pinned; the product gap behind it is KNOWN_ISSUES #15. |
| **A provider 429 was scored as a freshness failure.** | Dimension 4 (d4_01 in one pinned run) | A case that never reached the model counted against the system. Such cases are now unmeasured. |

Also found and fixed along the way (details in `eval/README.md`): the profile's default cook time (30 minutes, never set by the
user) was enforced as a hard cap; the extraction model sometimes filed "nut-free" under `avoid_ingredients` instead of
`dietary_restrictions`, and a deterministic detector now backs the model up; the cuisine name "Indian" or "French" never matched the
corpus labels "India" and "France", so the system told a user no Indian recipe existed while one was cookable; the default-time
nudge was dropped for exactly the top candidates by the repetition re-score; stored dislikes were enforced only by the model
reading one prompt line; a stored protein preference could not reach the request; the freshness bonus was missed when the pantry
item was a more specific cut than the recipe line; and, in earlier phases, a pantry freshness-decay bug on re-sighting an item,
long-expired items still being offered to the matcher, and a protein-ranking gap. Twelve defects in the suite's own scorers were
also found and corrected during preparation.

---

## 7a. Provider free-tier change (2026-11-07)
After the final scorecard, the provider's free tier was restructured. Live `x-ratelimit` headers now give `ministral-8b-2512` **2 requests/minute and 40,000 tokens/minute** (the Phase 1 console reading, used throughout the evaluation work, was 3.13 RPS and 625,000 TPM). Whisper on Groq reports 2,000 requests/day in its headers; its 20 requests/minute figure is console-sourced and unverified. Consequences:
- The runs recorded here were made under the old, faster allowance; the scores are unchanged by the tier, but a full five-dimension run at the current allowance needs about an hour and three quarters of rate-limit waiting (measured on 2026-12-26: 1 h 46 min) (about 205 provider calls at one per 30 s; the 118 in the table counts pipeline runs, which make two calls each) and cannot finish inside the CI job timeout. The scheduled nightly run was therefore removed (the workflow, `eval-full.yml`, remains for manual dispatch).
- Dimension 3 needs no API calls and still runs on every PR.
- Tokens are not the constraint: ~467,000 per full run (466,559 in the 2026-12-26 run) is about 5 cents at the rate the earlier 426,000 figure used, against the $10 monthly allowance, with pay-as-you-go disabled. Throughput is.
- Per-recommendation latency changed as well; see the README's operating characteristics.

## 8. Running it

```
# from backend/, with the demo pantry reset first for Dimensions 1 and 2
PYTHONPATH=. .venv/bin/python ../scripts/reset_demo_pantry.py --eval-clock
PYTHONPATH=. .venv/bin/python -m eval                 # all five dimensions
PYTHONPATH=. .venv/bin/python -m eval dimension3      # one or more by name
PYTHONPATH=. .venv/bin/python -m eval dimension4_mechanics   # either half of Dimension 4 alone (no model call, about 2 minutes)
```

Every run is pinned to 16:00 whatever the real time is (section 2, "The clock"). The pantry is pinned too: `--eval-clock` stamps
its rows at the pinned date (2026-12-26) and freshness is counted from that date. Until 2027-01-01 the rows were stamped at the real
time of the reset and counted from the real date, so Dimension 2's rankings depended on how long after the reset the run began (a day
later, 8 of 55 best-compliant answers changed; three days later, 52 of 55). `python -m eval dimension2` now refuses a pantry stamped
on any other date (exit 2, nothing scored). Re-record the baseline from ONE scorecard with
`python -m eval.compare <scorecard> --update --reason '<why>'`, which writes the scores and all the provenance hashes together.

The scorecard is written to `backend/eval/results/run_<timestamp>.json`; the process exits by itself (section 5, item 6, if it does not).
Dimension 3 needs no network; the others call the free-tier Mistral API.
