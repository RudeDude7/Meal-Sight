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

**The evaluation was grading with the system's own output.** Three of the five dimensions did it. Dimension 2's aligned check asked
whether a recipe carried the tag the filter had filtered on, and would have scored 1.000 with every tag wrong (found 2026-12-26; it is
the 45 contradictions in section 1). Dimension 5 did the same for the five tag-backed restrictions, and then judged protein with the
ranking's own function, so a change to either moved the answer and the grade together. Dimension 4 asked the system's normalizer whether
an expiring "butter" is used by a recipe that lists "Unsalted Butter": the system said no, and so did the check. The measure of how blind
the Dimension 5 check was: tag all 250 recipes vegetarian and it calls all 250 aligned; judged by ingredients it calls 99, so it flags 151
contradictions. Dimension 3 was clean, because somebody wrote its expected answers by hand. Two narrower instances remain and are logged
(Dimension 2's soft cuisine, Dimension 1's synonym map). The fix in each case was to write the evaluation's own rule from intent, in a
module that imports nothing from the code under test (`eval/ownrules.py`), and to show by corruption that it no longer moves when the
system's rule is broken.

**A scorer false positive that only fired when the ranking changed.** Dimension 2's rule counted "coconut milk" as dairy, and had since
the scorer was first written (`80dc2b1`). The system's own check already knew plant milks are not dairy. Nothing showed it because
the recommendation never happened to be a coconut-milk recipe: the baseline run chose Chakchouka, earlier runs Kumpir. After the modifier
and ranking changes the run chose Brown Stew Chicken, and the scorer called a chicken dish in coconut milk a kosher violation
(meat with dairy): the only hard-constraint violation on the record, and the most serious thing the evaluation can report, was a
bug in the evaluation. It was traced by re-running the case three times (it failed three times, the same recipe), then reading which
ingredient the scorer had matched. The fix is the evaluation's own plant-qualifier list, deliberately not shared with the system's
so a mistake in one cannot hide a mistake in the other. The lesson is the reverse of the tautologies above: a check can be wrong
against the system as well as agree with it too easily, and the wrong answer stays dormant until something changes which case it meets.

**What a count of twenty-two means.** Building quickly with an assistant does not spread errors evenly; it concentrates them in the
verification. Wrong code usually announces itself: it crashes, it fails a test, it looks wrong in the browser. A wrong check never does,
because its whole output is "passed". A type checker that checks zero files, a lint run read through `tail -1`, a test that cannot fail
because the fixture already made it true, a scorer that asks the system the very question the system is being graded on: each reports
success, and success is the one result nobody goes looking into. So twenty-two instances in one project is not carelessness that a more
careful week would have avoided. It is where this way of working puts its failures, and it will put them there again. The defence is not
trying harder to write correct checks; it is breaking the thing on purpose (remove the behaviour, corrupt the input, mutate the rule) and
watching whether the check notices. A check that has never been seen to fail has not yet shown that it can.

**The count.** Seven rows above. This week added three evaluation checks that could not fail (Dimension 5's restrictions and protein,
Dimension 4's food matching) and eight tests that passed with the behaviour removed: one in the pantry rule, two in the normalizer,
three in the protein work, one in the fresh-directory start (the suite's isolation had already created the databases it was supposed to
find missing) and one in the nutrition-table collision order. Eighteen in all at that point. The part worth saying is how the eight were found: by the
assistant's own mutation run, before it reported the change, and each test was strengthened until it failed with the behaviour removed.
The evaluation instances were found the other way: one was raised by the user and the others turned up when the assistant was asked
whether the same shape existed elsewhere.

**Past eighteen, four more (2027-01-02).** The isolation check: Dimensions 4 and 5 printed `real_data_untouched: True` while hashing the
scratch copies the run was pointed at, because the database path overrides the run is meant to set were exactly what the check followed;
it could not fail, inside the evaluation, reporting on the one thing the evaluation must never get wrong (found when the printed
fingerprints did not match the real databases'). And three Dimension 4 cases that passed without measuring the comparison they
claimed: d4_09 (confounded by completability), d4_11 and d4_14 (margins of 0.038 and 0.025), found by comparing every case's ranking
before and after the modifier change instead of waiting for them to fail. Twenty-two. The counting rule is the same as before: a check
that reported success while unable to detect the fault it exists for. Two things are not counted because they are different defects:
the coconut-milk scorer (a check that was wrong, above) and the pantry button below (a feature with no check at all).

**A red gate hides the next failure.** Dimension 3 needs no API calls, has hand-derived expectations and a threshold of 1.0. It was failing
4 of 32 cases (0.875) and nobody saw it: two cases broke with the staples change, one with the singularizer fix ("fries" stays "fries",
not "fry"), and one with the modifier decision (plain chocolate). The comparison gate was already red on provenance, so one more red
line did not read as news. Dimension 4's no-model run was in the same state for a different reason: its stand-in model returned an empty
extraction answer, which the required `request_summary` marker now rejects, so the mechanics run scored 0.067 and would have failed every
case. Both were found only when the suite was run offline, case by case, to see what the gate would say. A gate that is expected to fail
cannot be the only thing that reports a failure.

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

**We garbled those names ourselves.** The test-session pantry rewrote eight names as "garbled vision output". Five of the eight were our
own pipeline, broken three different ways: accent stripping ("cream or demi cr me", "cream demi ecr me"), a singularizer that turned "looks"
into "look" ("meat look like ham or pork", "meat look like pork or beef"), and container stripping that left a dangling preposition behind
("strawberry in"). The model wrote "Meat looks like ham or pork"; the match key damaged it in transit, and the wreckage was then cleaned up
and described as the model's. Only three of the eight were the model's own ("yogurt or dairy product champlain", "meat unspecified type",
"nut unspecified type"). A separate check of all 697 distinct recipe ingredient names showed the damage reached far less of the corpus than
of typed input (two names with accents, one recipe that could not match): the defect lived where people type. Fixing the key (a fold for
accents, a list of words that are not plurals, a dangling-word rule) changed one recipe's score across the whole corpus. The lesson is
about attribution: before a name is called the model's, check what the pipeline did to it.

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
has not been tested. (Investigated 2027-01-02: see `VISION_FINDINGS.md`. The two reachable Mistral models tie at about 0.54, three prompt
variants all scored lower, and the only model that scored higher, Qwen on Groq at 0.642, stops dead at about 63 photos a day, so the
live vision model is `ministral-14b-2512` and the dimension stays known-failing by choice.)

**The evaluation that depended on the hour.** Dimension 4 scored 15 of 15 at 16:20 and 12 of 15 at 18:01 on identical code,
databases and cases. The assistant's own prediction of what would change was also wrong. The cause was `get_context_signals`
reading the wall clock: the hour sets the meal type, and the meal type filters the recipe search, which dropped desserts at
17:00 to 20:59, and the cases' expiring-item recipes are desserts. That does not explain d4_13, which also failed in snack hours;
why it later passed 5 of 5 is not established. CI fires at arbitrary times, so the suite was not reproducible. The clock is
now pinned to 16:00 for every evaluation run, and what that leaves untested is stated, not hidden: freshness at dinner hours has
not been tested, and Dimensions 2 and 5 are not established as clock-independent (both have only ever run in lunch and snack
hours). Dimension 4 was also split so the part that can be
exact (no model call) is.

**We pinned the clock and left the dates.** The fix above was half a fix that read as complete from the day the clock was pinned (2026-12-26) until 2027-01-02, and the dependence on the date had been there for as long as the demo pantry had. The clock was pinned
so that the hour could not change a score, but pantry freshness is counted from the date, and the demo pantry's rows were stamped
with the real time of the reset and counted against the real date. So the days each item had left depended on how long after a
reset a run happened to start. Measured on 2027-01-02 against the same 75 cookable recipes: a run started a day after the reset
changed the best compliant answer in 8 of Dimension 2's 55 cases; **three days after, 52 of 55** (and in 16 of them the top-ranked
recipe now broke the case's own constraint); a week after, 40 of 55 and only 56 recipes cookable instead of 75. Nobody saw it because
the runs that were made began within minutes of a reset, and "reset the pantry immediately before the run" was written down as a
procedure. A procedure is what the pinned clock had replaced. The fix is the same one, applied to the second place: the freshness
calculation honours the pinned date, the demo loader stamps rows at the pinned moment (`reset_demo_pantry.py --eval-clock`), and a
run that includes Dimension 2 refuses, before any model call, a pantry stamped on any other date. A check now holds what had been a
habit. While proving the refusal tests, a first attempt broke the check on purpose and the run-level test went on to start a real
Dimension 2 run against the provider; the tests now fail fast if any dimension is reached.

**A correction applied case by case, twice, to a change that moved every ranking.** The modifier change made "Unsalted Butter" the
same line as "butter". Feteer Meshaltet (flour, water, salt, unsalted butter, olive oil) went from a 0.8 match to a 1.0 match in every
pantry holding the staples, and its composite from 0.555 to 0.675, a free competitor in nearly every case. The evaluation found out
one failing case at a time: d4_08 was re-derived on 2026-12-31, d4_09 on 2027-01-01, and each fix was right for its case and said
nothing about the others. d4_09 was corrected on 12-31 for Feteer and still confounded (its expiring-item recipe missed an
important ingredient while the alternative missed nothing, so it tested prioritisation against completability); when all the cases
were then examined together, d4_11 and d4_14 had fallen to margins of 0.038 and 0.025 over Feteer, passing while measuring almost
nothing, and d4_01, d4_02, d4_03 and d4_08 sat at 0.112. One cause had moved every ranking, in Dimension 4 and Dimension 5 alike, and
the systematic check (comparing every case's recorded ranking before and after) took an afternoon. It should have been the first
move after the change, not the fifth.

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

## 7. What property testing found, and what it could not

**The first property testing in the project.** Until this week the tests were examples somebody thought of. The pantry's container rule was
put under a fuzz: 1,006 operations on scratch copies (five seeds), plus 720 more inside the suite (six seeds of 120), and the rule was
enforced both in application code and by database triggers. The grocery plan's own invariants were held to the same kind of test: eight
seeds of 120 steps, clean after the fixes. The fuzz had found three ways to break the container rule that no example test had tried (a
count-only removal on a tracked row, blank plus blank, a fractional container count given with a size) and, on the plan, the "removed line
comes back after it was bought" bug on three of the first six seeds.

**A fuzz only finds bugs in the verbs it knows.** The plan fuzz exercised the operations it had been given, and undo looked like the only
writer that could corrupt a plan. Then a rename operation was added to the harness, and it found a second writer that broke the same
invariant (renaming a line onto a bought or removed name left it both stocked and on the list). Every other writer held. The coverage had
been a list of verbs somebody chose, and the second bug lived in the one nobody had listed. A property test states an invariant, but what it
checks it against is still the operations written into it.

## 8. The path nobody walked

A clean clone could not start the app, and the README path had, in effect, never been followed from nothing. Walking it in a scratch copy
with no `data/` found, in order: the grocery migration ran before the pantry tables existed ("no such table"), and the three servers
creating the same new database files at once failed with "database is locked"; `.env.example` held bare names with no `=`, so the copy the
README tells you to make failed with "Missing required environment variable(s)" even for the offline seed; a seed that failed printed its
traceback and then hung the terminal, because an open database connection kept the process alive; the README said the demo pantry has 90 rows
(it has 89); and the reset script refuses to run while any uvicorn or MealSight process is running anywhere on the machine, which nothing
said. Every unit test and every evaluation run had started from a machine that already had a working `data/`. Fixed by creating the databases
in order at startup, a corrected example file, closing connections on failure, and README text for each gap; a test now deletes the isolation's
pre-created databases before it starts the app.

**A headline feature that could not succeed.** "What can I make?" on the Pantry page scored each recipe by the fraction of the pantry
it used. With 103 items, passing the 0.6 bar meant a recipe using 62 of them; a recipe has 10 to 20 ingredients in all. The best recipe
on the real pantry scored 0.107 (it used 11 of 103 items), the answer was always "No recipes use a high enough proportion of what's in
your pantry yet", and the fuller the pantry the lower every score, the opposite of the intent. The formula was right for the question
the tool was written for ("recipes that use this short list") and wrong for the button, which asked a different question of the same
tool. It had passed every test because it had none of its own: the tool's tests used lists of three ingredients, and the component had
no test file. It was found by a person using the app on a pantry of realistic size, in a manual pass, and it would have failed on any
pantry over about 20 items. Fixed by a second mode that asks what the matcher already answers for Home (how much of each recipe the
pantry covers, and which are cookable); on the real pantry it now returns 84 recipes. The button and the tool each have a test that
fails with a 100-item pantry.

## What this changed about how it is built

- A rule has one definition, callers import it, and a test fails if a second appears.
- A new test is shown to fail with the behaviour removed, and the count is recorded.
- The local check is the CI check, by the same command, judged by its exit code.
- A figure is quoted only if a script in the repository produces it; otherwise it is dated or left out.
- Real data is touched through the backup API on a copy, behind a guard, never by file copy and never by default.
- An evaluation check takes its expected answer from a rule written for the evaluation (or by hand), never from the code under test; a corruption test shows it does not move when the system's rule is broken.
- A gate that is expected to fail is not the only thing that reports failures: each dimension that can run offline is run offline, and its own result is read.
- A README is followed from an empty directory before it is trusted.
