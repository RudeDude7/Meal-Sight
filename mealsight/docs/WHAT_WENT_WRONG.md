# What went wrong, and what changed

MealSight was built in phases over about four months, with an AI coding assistant doing much of the writing. This is an account
of the defects that cost the most, grouped by what they had in common, with what each cost where it was measured and what
changed afterwards. It is not a changelog. The raw material is `notes/phase_11_final_fixes_running_log.txt` and the phase
notes; every figure here is from them, and where one failed to reproduce it says so. "The assistant" means the coding assistant;
"the model" means the language model inside the product.

A sentence from the evaluation notes, written when the first of these was found, covers all three classes: *in nearly every case
the individual functions were correct and unit-tested; the defect was in the seams: data not passed, passed in the wrong form, or
never wired.* A unit test of a function cannot see a missing call.

## 1. One concept, defined in more than one place

When a rule was written down twice, the copies drifted.

| What | What it cost | What changed |
|---|---|---|
| **Dietary restrictions reached the prompt but not the filter.** Avoid lists were prompt text only; `match_rank` discarded restrictions; a saved profile's restrictions were ignored; the "if you're missing something, try" display sent no restrictions at all. | The substitution display offered substitutes the matcher itself rejects: of 57 shipped substitutions, 21 broke vegan, 4 vegetarian, 4 nut-free and 2 gluten-free. Nut-free profiles were shown almond milk and cashew cream. | Restrictions are enforced in code against ingredient lists. The substitution path now passes them and applies the existing filter (no second one); across the whole table and all five restrictions it offers zero violating substitutes. |
| **Cuisine keys.** Scores were written as `Italian` and read as `italian`. | Cuisine learning never changed a ranking outside tests. | Fixed at the boundary (one canonical key where scores are written and read, shared cuisine families), not with a `.lower()` at the broken call site. |
| **Two word lists for dietary tags**: the generator that tagged recipes and the lexicon that enforced restrictions. | 45 tag/ingredient contradictions across 36 recipes (tags that contradicted the recipe's own ingredients). Dimension 2 had also been checking tags against the tags the filter used, so it would have scored 1.000 with every tag wrong. | One lexicon; Dimension 2 now checks ingredients, not the filter's own output. Both new word lists were written by the assistant in one session, so they share its blind spots. A third list still lives in `scripts/audit_recipe_data.py`. |
| **Duplicate ingredient lines** in the recipe data. | 58 recipes with exact duplicate lines (62 after normalisation); the cook used the last duplicate. | Merged at seeding (109 lines removed; corpus hash `e10cdd72f5a0` to `98dc361f9ff2`). |
| **Synonym lines never deducted.** The cook compared a recipe's own spelling ("Flour") with the pantry's canonical name ("all purpose flour"). | 161 of 1,375 matched lines (11.7%) across the corpus, 17.4% on the real pantry. The UI surfaced only three skip reasons, so these simply never went down. | The cook uses the matcher's canonicalisation; the new tests fail if it is reverted. |
| **Rounding in three places.** The cook and the "have enough?" check each carried the round-up rule, held together by a 704-case test; the shopping list was a third copy. | At one serving, 99 of the corpus's 114 quantified lines for eggs, cans and similar items are fractional, so a list that summed fractions and rounded the total said "1 tin" for four days of a tin. | One function (`amount_to_deduct`) for what a cook takes; the list uses it per cook. A test compares list and cook line by line over 50 recipes at 1, 2, 3 and 5 servings; 9 of 10 cases fail if the list goes back to exact sums. |
| **What a unit word is, in four to six places.** A trailing-`s` strip copied into four files, plus three tables (the parser's aliases, the conversion factors, a pair table of exceptions). | "glass" became "glas", "boxes" "boxe", "bunches" "bunche"; a pantry row typed "2 bunches" could not be drawn from by a recipe line saying "bunch". An earlier fix for "bags" was a local helper for the reported symptom. | One module, `mealsight/units.py`; a scan fails the build if a second table of unit spellings appears; the web app reads generated data and a shared word list is tested on both sides. |

The response was the same each time after the first few: stop fixing the call site, find where the second definition lives, leave
one, and add a test that fails when a second appears.

## 2. Computed, then dropped

Data that was produced and then thrown away before anything used it. Each of these looked fine from the outside.

- **`ingredients_used` was NULL for every cook made from the app.** No path sent it, and the server stored it as received, so the
  meal history never recorded what a meal used. The cook now plans the deduction read-only first and records the recipe's own
  names before it writes anything.
- **A typed request was dropped.** The extraction step produced wanted dishes and ingredients, but put them in a field the fusion
  step never carried; `conflicts_detected` was filled only by a voice-versus-text clash and never shown. The cross-feature
  tester runs found the typed request silently dropped in 4 of them. It now has its own fields, and "About your request" says
  what could not be met.
- **The cuisine was thrown away at the last step.** "I want something Mexican" returned a Polish pancake dish. The profile left
  one Mexican recipe in 250, it could not be cooked from the pantry, and the search's viability check dropped the cuisine to find
  something cookable. The rule now: a cuisine the user typed is answered or honestly refused, never quietly swapped. The miss had
  been stated only in the reasoning panel, and the request audit excluded cuisine because that panel was assumed to cover it.
- **A ranking term vanished (the assistant's change).** The repetition re-score of the top candidates rebuilt the composite score
  without the time-fit term, so the nudge silently disappeared for exactly the recipes it was meant to move. The weight sweep
  that found it had its own bug: it patched a name that resolved to a function, not the module, so its first result ("no weight
  changes anything") described the harness. The sweep now asserts that the patched value is the one in effect.
- **Which pantry row answered a grocery line was not recorded.** A line bought under another name left no trace of what answered
  it, so deleting that row could never bring the line back. This is the missing `stocked_as`, found while fixing a stocked line
  that never returned, and it is the same shape as the others.

## 3. Verification that could not fail

The worst class, because it reports success. In the first six rows the check passed because of what it did not look at. The
seventh is the reverse.

| The check | Why it could not fail | What changed |
|---|---|---|
| `tsc --noEmit` | The project's `tsconfig.json` lists no files itself (it only references others), so the bare command checks zero files and exits 0. Every "type check clean" the assistant reported in that session was vacuous; CI failed with six type errors. | `npm run check` runs the CI frontend job in its own order; never bare `tsc`. |
| Lint through `tail -1` | A blank last line was read as success; the exit code was never read. CI then failed on lint. | Lint is judged by exit code, unpiped, after the last edit. |
| "Both left the basket" | Checked on a list created by the new code, so it could not see old stored data (a bought line that stayed stuck). | Reproduce in the browser on a copy of the real database before changing anything; stored lists were repaired by a migration (`grocery_migrate.py`). |
| A fix and its test | The first unit-comparison test (2026-12-13) covered cup/cups, Clove/cloves and g/G, forms the blunt rule already handled. The forms that failed later (box/boxes, bunch/bunches, loaf/loaves, "grams" against g, Tablespoon against tbsp) were not in it. | A shared word list that includes the cases that were wrong, read by both the backend and the web tests. |
| A page check | The claim that no page showed "bunche" or "glas" was run against `/grocery`, which is not a route (the page is `/grocery-list`). It found nothing because the page was blank. | Re-run on the right URL; the correction is entry 113 of the log. |
| A draft test | The test that a dismissal lapses when the need grows passed with no dismissal at all, because a line that is not dismissed comes back anyway. Found by removing the behaviour and watching the test not notice. | It now asserts the line stays gone before the need grows. |
| A check that worked, discarded | The test for "the dislike check is unreachable" was dropped because the runner appeared to fail on the mocked error. The check was sound; the setup was not. A `beforeEach` returned the mock (`() => mock.mockReset()`), which Vitest treats as a cleanup function and called, and the call threw. | Braces on the `beforeEach` (commented in both files); the test was restored, a dedicated hook test and a failure test were added, and the swallow test was confirmed to fail with the hook's `try/catch` removed. |

A check that cannot fail and a check discarded for failing are the same mistake from opposite ends: in both, the result was
not read as evidence about the thing it was supposed to test. The log does not say how long the dislike check went without a
test.

The same failure turned up in the tool used to catch it: twice a mutation check "passed" because a string replacement did not
match (a formatter had changed the code) and nothing had been mutated. Edits made for a check now assert that they applied.

The standing response is to **remove the behaviour and watch the new test fail**, and to record it. One count is firm: the
list-versus-cook test fails in 9 of 10 cases with the old rule restored.

## 4. When the defect was the model's

**The reasoning step invented facts about the recipe.** A manual check ran 10 fixed requests through the pipeline, read each
sentence of the recommendation's explanation against the recipe and the pantry, and counted what the data did not support. 7 of
the 10 runs contained at least one unsupported claim and 6 a false ingredient claim. The pattern was specific: the model
attributed pantry items to a recipe that did not use them ("uses ham, which is expiring in 2 days", for a recipe with no ham;
"uses tomato" on a recipe with none). Other claims were wrong in the same way: a 45-minute cook time called "within the
30-minute max", and "the protein preference is met" for a recipe with no fish when fish was the request. Every number the model
quoted was correct. The likely cause was the prompt, which said a recipe "uses an ingredient that's about to expire" without
naming which one or listing the recipe's matched ingredients; that was not tested.

What changed: the factual parts of the explanation are rendered from data, and the model no longer writes them. The check was
not re-run afterwards, so there is no figure for the new rate. The README says so, and the argument for the fix (the failures
were in what the model synthesised, never in what it quoted) is a design argument, not a measurement. The check also used one
fixed set of requests and one model at temperature 0, so it describes one configuration, not a distribution.

**The extraction step inverted a request.** "Anything with chicken, for 4 people" was extracted as `avoid ingredients: chicken`,
the opposite of the request, and the recommendation then correctly avoided chicken. It was found in the same runs and left
untouched at the time. Later work gave wanted foods their own fields (entries 90 and 91), but this phrase has not been re-checked.

## 5. Measurement

**The overlap figure.** The meal planner prefers recipes that share ingredients; the question was how much that saves.
The first number, "about 22%", was 7 distinct ingredients against 9 on one five-day plan on a pantry that no longer existed. It
was retracted (it was only ever in notes, never the README) and replaced by 4.4% from a 125-scenario harness. That harness was
never committed. Re-running its surviving scripts on the current code gave a mean of 1.9% and 1.3% and a pooled 7.7% and 6.4%,
and 84 of the 125 scenarios gave a different answer than before, so 4.4% could not be reproduced. The figure in the
docs now comes from a script in the repository, `scripts/measure_overlap_effect.py`: **pooled 3.4%** (1,333 distinct ingredients
against 1,380), **median 0%**, and the term helped in 35 of 100 scenarios, changed nothing in 41 and made the plan worse in 24.
The mean of per-scenario percentages (-6.5%) is not quoted: a plan needing 1 ingredient instead of 3 scores -200%, so tiny
denominators dominate.

**Dimension 1 fails, and the bar was not moved.** Vision ingredient extraction scores F1 0.5478 against a 0.60 threshold. The
threshold was set against the model the project first used (mean F1 0.64); the provider retired it, and the replacement scores
lower. Lowering the bar to fit the replacement would have turned a measured result into a pass by definition, so the dimension
is recorded as known failing at 0.5478. CI gates on regression instead (tolerance 0.035, from a 0.031 spread across six runs),
so the failure is visible and cannot get worse unnoticed. Whether a paid tier that restores the larger model would clear the bar
has not been tested.

**The evaluation that depended on the hour.** Dimension 4 scored 15 of 15 at 16:20 and 12 of 15 at 18:01 on identical code,
databases and cases. The assistant's own prediction of what would change was also wrong. The cause was `get_context_signals`
reading the wall clock: the hour sets the meal type, and the meal type filters the recipe search, which dropped desserts at
17:00 to 20:59, and the cases' expiring-item recipes are desserts. That does not explain d4_13, which also failed in snack hours;
why it later passed 5 of 5 is not established. CI fires at arbitrary times, so the suite was not reproducible. The clock is
now pinned to 16:00 for every evaluation run, and what that leaves untested is stated, not hidden: freshness at dinner hours has
not been tested, and Dimensions 2 and 5 are not established as clock-independent (both have only ever run in lunch and snack
hours). Dimension 4 was also split so the part that can be
exact (no model call) is.

**One more, the assistant's.** A set of nutrition figures quoted after the first weights stage had been measured against a
density table the assistant had transiently broken while testing an idea. The committed code was right and the numbers were not.
It was found, re-measured on the committed code, and the log carries the correction beside the original.

## 6. What the test suite was not doing

**It could reach the live pantry.** Nothing redirected the global databases, so any test or script that omitted an explicit
database used `data/`. Measured on stand-in copies: 15 tests opened a live database and 10 changed live files at the byte level
(nine of them start real MCP servers); no row changed. A scratch probe written by the assistant called a function without naming
a database and read the real pantry (read-only). An autouse fixture now gives every test its own empty databases, and
`scripts/harness_guard.py` refuses a script whose database paths lead into `data/`. With the fixture in place **52 tests
failed**: 43 only needed the tables to exist (they had been depending on the real database's schema without saying so), and 9
needed real data; those nine are marked `requires_seeded_corpus` and get a private copy of the corpus.

**Its backups looked healthy and were not.** The databases run in SQLite WAL mode, where recent writes live in a separate file.
Copying only the database file loses them, and the copy still opens, passes `integrity_check` and shows rows. The script that made
the 21 `pantry.pre_reset_*` backups used `shutil.copy2` and compared MD5s of the main file only; on a scratch database with three
rows living only in the WAL it copied none, and its checksum said "match". Judged by the gap between each copy and the source's last
checkpoint, 9 look sound, 9 are suspect (2 to 33 minutes of possibly missing writes), 2 are the most suspect (over two hours), and
1 cannot be judged. They cannot be remade because each source was reset. The script now uses SQLite's backup API and compares
every table; `data/backups/README.md` gives every file its verdict. The assistant fell into the same trap once more while
investigating: a plain file copy of the corpus had silently lost the reparse that lived in its WAL.

## What this changed about how it is built

- A rule has one definition, callers import it, and a test fails if a second appears.
- A new test is shown to fail with the behaviour removed, and the count is recorded.
- The local check is the CI check, by the same command, judged by its exit code.
- A figure is quoted only if a script in the repository produces it; otherwise it is dated or left out.
- Real data is touched through the backup API on a copy, behind a guard, never by file copy and never by default.
