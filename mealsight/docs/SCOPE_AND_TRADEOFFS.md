# Scope and tradeoffs

What MealSight deliberately does not do, and why. These are decisions, not defects: each was a choice made with the
constraint stated beside it. Defects live in [KNOWN_ISSUES.md](KNOWN_ISSUES.md); measured evidence lives in
[EVALUATION.md](EVALUATION.md). Where "what would change" is given, it is a description of the work, not a commitment.

## Architecture and scale

The project is a single-user demo on free tiers. Everything below follows from that one decision.

| Decision | Reason | What would have to change |
|---|---|---|
| **Single user, no authentication.** One pantry, one default weather location. Taste preferences are per browser (localStorage, sent with each request and laid over the server profile for that request only); the pantry, history, grocery list and rated-meal cuisine scores are shared by every visitor. | Auth and per-user isolation add a large surface that a one-person pantry does not exercise. | A user table and login, a user id on every row in all three databases, per-user location, and session ids bound to the requester. |
| **Three SQLite files** (`pantry.db`, `recipes.db`, `user_intelligence.db`) **on an ephemeral filesystem.** Render's free tier loses runtime writes on restart or spin-down, so the demo resets to the seeded pantry. | SQLite needs no service and keeps seeding offline and deterministic. A reset demo is a clean demo. | A hosted database (Postgres) for anything that must persist or take concurrent writers. The data layer is already behind one connection module. |
| **MCP servers are stdio subprocesses owned by one process.** | The simplest transport; no network surface, no extra services to host. | Convert each server to an HTTP service and point the client manager at URLs. Until then, a second instance would spawn its own copies. |
| **Rate limiting, caching and session state live in process memory** (the provider rate limiter, the load-once reference caches, the run session store). | One worker, one limiter, nothing to coordinate. | Move the limiter, the sessions and the caches to a shared store such as Redis. With a second instance each would hold its own count and its own sessions, so the provider limit would be exceeded and a WebSocket could land on an instance that does not know the run. |

## Model and provider constraints

- **A lone text recommendation takes about 3 seconds; the next one within the minute waits.** The free tier allows
  2 requests and 40,000 tokens per minute per model (measured from response headers), and a text run makes two model
  calls. The limiter is a sliding "2 in any 60 seconds" window, because that is what the provider enforces (two
  requests a second apart were both accepted and the header counted 2, 1, 0). Before 2026-12-30 it spaced calls 30 s
  apart, which refused a burst the provider accepts: a lone text run took 32 s, 28 of them waiting. Throughput is
  unchanged at 2 requests a minute; when a request does have to wait, the page counts down the real wait ("this
  minute's 2 are already used. About N s to go"), measured from the oldest request in the window.
- **Latency options considered and not built (2026-12-30).**
  - *Extraction on `ministral-3b-2512`* (it has its own 2-a-minute counter, so extraction and reasoning would not
    queue). Buys throughput a demo does not need, and costs an extraction-quality evaluation on a smaller model that
    reads the request.
  - *Extraction on Groq* (`gpt-oss-20b` or `qwen3.8-27b`; about 0.3 s a call). Capped at 100 requests a day (about 50
    recommendations), needs a new chat provider, and sends the user's typed text to a second provider.
  - *One call for extraction and reasoning.* Impossible for a good reason, and one that will be proposed again:
    reasoning chooses among candidate recipes, and the candidates come from a search that needs the extracted
    constraints. One call would choose first and filter afterwards, applying the dietary filter AFTER the choice. A
    restriction is a hard filter and must run before anything is chosen.
  - *Skipping the reasoning call when one candidate remains.* A product decision, not a latency fix: with one
    candidate the model is justifying a result rather than choosing one, and what it writes is the explanation the
    user sees.
- **Dimension 1 fails at about 0.54 against a 0.60 threshold, and the threshold was kept.** It was set against
  `mistral-medium-2505` (mean F1 0.64). The provider retired that model and the medium tier is unavailable on this
  account's free plan. Lowering the bar to fit the replacement would turn a measured result into a pass by definition.
  CI gates on regression instead, so the failure is recorded and cannot get worse unnoticed. Why the live vision model
  is `ministral-14b-2512` and not the model that scored 0.094 higher is the next section.
- **A paid tier removes the rate-limit wait. This was a cost decision, not a technical limit.** The account has a $10
  monthly allowance with pay-as-you-go disabled, so the project cannot incur charges. A full evaluation costs about
  4 cents of tokens; throughput, not money per run, is the constraint. Whether a paid plan would also restore the
  medium vision tier, and so clear the 0.60 threshold, has not been tested.

## Which vision model, and why not the one that scored higher

**Decision (2027-01-02): photos are read by `ministral-14b-2512`. Dimension 1 stays known-failing at about 0.54, the
0.60 threshold is unchanged, and the gate does not go red for it.** Qwen 3.8 27B on Groq scored higher and was not
chosen. The reasoning is recorded here because it is a choice of the lower score, made with the measurements below.

**All three models, the same 30 photos, the current production prompt, one run each** (F1 on the model's own item
names, scored by the evaluation's matcher, visibility-adjusted):

| Model | F1 | Precision | Recall | Note |
|---|---|---|---|---|
| `ministral-8b-2512` (the model until 2027-01-02) | 0.548 (0.551 after the system cleans the names; 0.556 in the recorded run) | 0.651 | 0.474 | |
| `ministral-14b-2512` (the model now) | 0.535 (0.540 cleaned) | 0.669 | 0.449 | better than the 8b on 13 photos, worse on 15; mean difference -0.012 |
| `qwen/qwen3.8-27b` on Groq | 0.642 | 0.748 | 0.565 | better than the 8b on 22 photos, worse on 7, tied on 1 |

- **The 14b ties the 8b.** The difference is inside the 0.01 to 0.03 that the same model moves between runs.
- **Qwen is better, and the evidence is one full run plus a partial repeat.** The paired gain over the 8b is **+0.094,
  with a 95% paired bootstrap interval of +0.045 to +0.144**, which excludes zero. Photos 1 to 9 were run twice and
  scored 0.584 and 0.588 (five of the nine item lists identical), so it is stable where it was repeated. Those nine are
  the hardest for Qwen: the 8b scores 0.616 on them, so all of Qwen's advantage comes from photos 10 to 30. A second
  full run was not made, because Groq's daily cap (below) stopped it.

**The two providers limit differently, and that is the decision.**
- **Mistral's limit is a rate.** Every model on the key is 2 requests and 40,000 tokens a minute, counted **per
  model**. Hitting it costs a wait of up to a minute; it never stops the feature.
- **Groq's limit is a hard daily stop.** `qwen/qwen3.8-27b` is 100 requests a day and 8,000 tokens a minute, and
  **200,000 tokens a day**, which is the one that binds. The headers show the first two; the daily token limit appears
  only in the error body. A photo call costs about 3,100 tokens (the image included), so the day allows **about 63
  photos**. This was found by hitting it on 2027-01-02: "tokens per day (TPD): Limit 200000, Used 198352, Requested
  2811". After that the bucket refills at about 2.3 tokens a second, one photo every 22 minutes.
- **What 63 photos a day means.** One Dimension 1 run is 30 of them, so two evaluation runs use the whole day. A shared
  demo where strangers may upload photos (`SECURITY_AND_PRIVACY.md`) would stop working after a few dozen visitors, with
  no recovery until the next day. A feature that dies for the day is worse than one that makes you wait.
- **What it would also have cost.** A new provider class (the vision path is built on Mistral's), a daily token budget
  that survives a Render restart (the limiter models only a 60-second window), a fallback path for the day the budget
  runs out, and a change to the privacy notice and document, which say photos go to Mistral.

**Why the 14b, if it does not recognise better: it has its own bucket.** The rate limit is counted per model. With
vision, extraction and reasoning all on the 8b, a photo recommendation with a typed request made three calls into one
2-a-minute window, and the third waited. On the 14b the photo call does not spend one of the 8b's slots.

**Measured end to end** (a photo and a typed request through the whole pipeline, idle buckets, a fresh process each
trial, 75 seconds apart, three trials per model, interleaved):

| Vision model | Total time | Limiter wait | Model calls (seconds) |
|---|---|---|---|
| `ministral-8b-2512` | **62.2, 62.4, 63.3 s** (mean 62.6) | 53.7, 55.1, 53.8 s, all on the third call | 1.5, 6.8, 1.1 |
| `ministral-14b-2512` | **8.9, 12.9, 8.1 s** (mean 10.0) | none | 1.9, 7.0, 1.5 |

The estimate made from the limiter's settings before measuring was 20 to 30 seconds; the real figure is about 10,
because the calls themselves take 1 to 7 seconds and nothing waits. With two photo recommendations started at once,
both vision calls and both extractions were granted immediately, and only the two reasoning calls waited (54 s), because
the 8b's window held four calls for two slots. Per-model bucketing holds under load. It does not remove the wait for a
second user: the 8b still serves two calls per recommendation, so sustained throughput rises from about 0.67 to about 1.0
recommendations a minute, not more. A photo with no typed request was already two calls and is not changed by this
(stated from the limiter's rules, not measured). Call times: Qwen about 2 s, the 8b a median of 5.8 s, the 14b a median
of 7.5 s (90th percentile 8.9 s).

**Why the score is low, and why the prompt is not the lever** (detail and method in `VISION_FINDINGS.md`, 2027-01-02):
- **Misrecognition, not blindness.** Of 566 labelled items, 291 are missed, and 209 of those are nine items (goat cheese
  29 photos, butter 27, corn 25, sugar 25, spinach 24, green beans 23, heavy cream 19, shrimp 19, flour 18), which are
  packaged or bagged. Of 147 wrong predictions, 100 are look-alikes for an item missed in the same photo (56 green
  leaves named lettuce, celery or avocado; 44 tubs named mayonnaise, cream cheese or peanut butter). The model sees
  something there and names it wrongly. Fewer than 2% of the misses are a correct item named differently.
- **Three prompt variants all scored lower** on the 8b (0.506, 0.495, 0.482 against 0.551); a fourth broke the output
  format. The conservative prompt is not what holds the score down.
- **The scorer is not inflating it.** Counting exact names only, with no synonyms or modifier credit, the score is 0.525
  on the model's own words (0.544 after cleaning). The labels are sound: the items I looked for in three photos were all
  visible.

**The trade, stated plainly.** About 0.09 of F1 on a dimension that already fails was given up for a feature that keeps
working all day and answers in about 10 seconds instead of about a minute. If Groq later offers a daily budget that fits
a demo, or the daily cap can be covered by a fallback, the comparison above is the evidence to reopen this with.

## Data scope

- **250 recipes from TheMealDB.** Enough to exercise matching, ranking and refusal; far from a general corpus. The data is
  British- and international-leaning, which also shapes the dietary tags (see KNOWN_ISSUES #1).
- **The demo pantry is one pantry.** It is real photo output (kept uncurated, vision noise included), hand-added
  oils, salt and spices, and a hand-added `kitchen_basics` section of what a typical kitchen holds (eggs, rice, pasta,
  stock and so on); 73 of 250 recipes are cookable from it under the gap rule (re-measured 2026-12-29; 68 before water and ice stopped being treated as shoppable; the older "9 from the photos and spices alone" was measured before that change and has not been re-measured).
  Refusal is still common for a constrained request, and every evaluation pass describes this pantry, not pantries in
  general.
- **Ingredient equivalence is a short, explicit list, not a taxonomy.** A pantry "bread" partly satisfies a recipe's
  "baguette" (a partial match, scored at the substitution weight; `GENERIC_PARENT` in `matching/specificity.py`), and
  that is the only such pair, because it is the only one a real recipe line has needed. An audit of the corpus found
  where the same shape exists and does not yet have an entry: oil (olive, vegetable, sunflower and others; 130 recipes),
  sugar (11 kinds), cheese (11 kinds), tomato (7 kinds, including "vine tomato"), stock (chicken, beef, vegetable, fish),
  vinegar (6), cream (7), rice (4), flour, butter (salted/unsalted), and pasta shapes against "pasta". Some of these are
  not interchangeable (a "green pepper" is not the spice, "ice cream" is not cream), which is why each entry is a
  claim made from evidence rather than a rule applied by head word. Not added.
- **Nutrition values are compiled estimates.** The file's own provenance header says the original 136 entries were
  hand-curated against USDA FoodData Central and the other 373 are typical per-100 g estimates, none individually
  verified. They are suitable for relative comparison and not for clinical or allergen use. The app does not present
  them otherwise.
- **Shelf-life figures are category-level estimates** from typical food-safety guidance, used to flag an item that is
  getting old, not to certify that it is safe.

## Two ways a photo reaches the pantry

- **Home: fast, unreviewed.** A photo on the Home page is read by vision and merged into the pantry immediately, because
  it serves "what can I cook right now" and speed matters there. The page now says how many items it added and links to
  the Pantry, but it does not ask first.
- **Pantry: deliberate, confirmed.** "Add groceries from a photo" is for coming back from the shop. Vision *proposes*
  items; each becomes an editable form (name, quantity, unit, category and the expiry fields), pre-filled with what vision
  found and the shelf-life table's estimate, and blank wherever vision found nothing. The user corrects, removes what is
  wrong, adds what was missed, and confirms. **Nothing is written until then.** Vision scores F1 0.5478 on this corpus (precision 0.65), so
  roughly a third of what it reports is wrong, and more on a cluttered shelf, which is why this path exists.
- **Add, not replace, by default.** What was just bought comes on top of what is already there, so a confirmed quantity is
  added to existing stock. Replacing would silently erase the rest of the stock. Each item that already exists shows the
  arithmetic ("Already in your pantry: 6 count. Adding 4 makes 10") and an add/replace choice, because correcting a count is
  a different statement from buying more.
- **One scan, one purchase.** Each scan issues a single-use ticket that confirming spends, so a second press of Confirm or a
  replayed request cannot add the same groceries twice. Photographing the same fridge again is a fresh scan, and the
  existing-stock line is what makes the double count visible before it happens. The Home path has no such guard
  (KNOWN_ISSUES #9).
- **Both paths share the reading and the merge:** `analyze_fridge_photo` (validation, MPO handling, the vision call,
  canonical names, categories) and `update_pantry` (the merge, the shelf-life estimate). Only what is genuinely different
  is separate: turning a reading into proposals, applying confirmed items, and the confirmation screen.
- **Photograph one item at a time.** A single clear item is read far more accurately than a shelf. The page says so in one
  line, and says it again (once) only when a scan returns eight or more items.

## Unidentified vision output, and corrections that stick

**How "vision was unsure" is detected.** By the wording of the name, not by the `confidence` field. Measured on real vision
output (112 items over 9 benchmark photos, plus 49 over 3 earlier): confidence was never "low", and it gave "high" to
hedged answers ("pre-sliced ham or meat", "dried beans or lentils") and "medium" to plain correct ones ("blueberries",
"cucumber"). What the model does reliably when unsure is say so in the name ("likely", "looks like", "unspecified", "X or Y").
`mealsight/utils/vision_uncertainty.py` reads that, and believes a "low" confidence only as a tiebreaker.

**What is done with it.** A hedged name that still says something specific is kept as vision wrote it. A name that says
nothing ("meat unspecified type") becomes "unidentified meat", numbered when there is more than one in the batch or
already in the pantry ("unidentified meat 1", "unidentified meat 2"). Vision's own words are kept on the row (`vision_text`,
`vision_confidence`, `vision_uncertain`) and shown as "Vision wrote ..." beside it.

**Remembered corrections are a per-installation alias, not a synonym.** Stored in `pantry.db` and applied when a photo is
read (so the capture screen shows the corrected name before anything is written), never at merge time (merge also serves
hand edits, and an alias applied there could not be undone by renaming). They never influence recipe matching and never
enter `recipes.db`: that corpus is pinned reference data, and one person's correction of one blurry photo must not change
what an ingredient means for recipes. The latest rename wins, renaming back removes the alias, and the Pantry page lists
every alias with a Forget button.

**Aliases apply only when the model repeats the same wording.** Vision re-words hedged answers between runs of the same photo,
so a remembered correction can only help when the wording comes back. In one live check, 2 of 4 corrections applied on the first
re-scan and 1 of 4 on the second (KNOWN_ISSUES #7). Matching by meaning would do better and was not built.

## How expiry works

- **Three sources, never blurred.** An item's expiry date is **printed** (the user typed the date from the pack),
  **derived** (the user gave a manufacture date and how long it lasts; the date is computed and both facts are kept) or
  **estimated** (the day it was added plus a shelf life guessed from a table of 508 reference rows). The source is stored
  with the date and shown in the UI: a printed or derived date carries a "date on pack" or "from made date" Stamp and is
  written as a date; an estimate is a quiet "~5d left (estimated)" with the date it assumes on hover. "What the carton
  says" and "we guessed" must not look alike.
- **Estimates are defaults, not facts.** For unpackaged produce there is no date to read, so the table is the best
  available guess. It was audited against typical USDA storage guidance; three rows were wrong and changed (whole winter
  squash 10 to 30 days, and pine nuts recategorised out of produce), and the known weaknesses are listed in
  KNOWN_ISSUES #8.
- **Food up to two days past its ESTIMATED shelf life still counts as available for matching, and earns nothing.** Shelf life
  is an estimate, and refusing anything past it would make a real pantry unusable. The freshness bonus gives that food nothing,
  so it can be cooked but is never pushed.
- **Expired items are separated, not hidden.** They are moved out of the main list into a panel above it (most overdue
  first, five shown, the rest one click away) with a count in its header, so a long list stays readable and nothing is
  buried. Each has a one-click "Throw out", which uses the existing `log_waste` tool (logs the waste and removes the
  item). An expired estimate also says why it is expired and invites the user to set the real date.
- **Days are calendar days in the viewer's timezone.** The page sends its IANA zone with every request that counts days,
  and the server counts both "today" and the day an item was added in that zone. Previously the server counted in UTC
  while the page showed the viewer's clock, which disagrees by a day for several hours around local midnight.
- **A photo never overrides a date the user typed.** Seeing an item "fresh" can restart a guessed shelf life; it cannot
  contradict the carton.

## Photo formats

- **Accepted: JPEG, PNG, WEBP, and iPhone MPO.** MPO is a JPEG container (HDR and gain-map photos) that carries a .jpg
  name; it is reduced to its primary frame and treated as JPEG from the API edge onwards (`utils/images.py`), so the vision
  provider never receives the multi-frame file.
- **Not accepted: HEIC/HEIF, the iPhone's other format.** The server cannot decode it (no HEIF library is installed, so it
  fails as "not a readable photo", not as an unsupported format), the vision provider does not take it, and the browser form
  rejects it first with wording that says what to do. Accepting it would take `pillow-heif` (a native libheif wheel, which
  adds to the Docker image), a HEIC-to-JPEG step beside the MPO one, and `image/heic` and `image/heif` in the frontend's list.
  iOS usually converts a HEIC to JPEG when it is chosen through the photo picker for a form that accepts only JPEG, PNG
  and WEBP, which is why this has not been the first thing to build.

## Quantity: what "enough" can and cannot say

The matcher decides whether an ingredient is PRESENT. A recipe that wants three eggs matches a pantry with one, and
`can_cook` stays true. Since 2026-12-14 the recommendation, the what-if explorer and each planned day also show a
**sufficiency note**: lines measurably short ("Eggs: have 1 of 3"), and a count of lines that could not be checked. It is a
display only. It never changes `can_cook`, the score, a threshold or any evaluation baseline (every provenance hash and all
250 match scores were identical before and after), because a gate that bites only the measurable lines is arbitrary:

- **Only about a fifth of lines can be checked** on a pantry where nobody has entered container amounts. Measured on the
  demo fixture (which has none), on 2026-12-29: of 522 matched lines in the 73 recipes cookable from it, 96 (18%) were
  checkable and 426 not, which is 1.3 checkable lines per cookable recipe (median 1). On 2026-12-14 it was 19% of 491 lines
  in 68 recipes. On a real pantry, 36% of the lines in its cookable recipes and 50% across the corpus (measured 2026-12-14,
  before container sizes were entered there; not re-measured). Blocking the one recipe that is measurably short while a dozen
  unmeasurable ones pass would look rigorous and be selective.
- **Unknown passes, visibly.** "Quantities not checked for 4 of 6 lines you have" is always shown, with the reason per line.
  Treating unknown as failing would leave 0 of 68 demo recipes cookable (counted 2026-12-14; not re-counted). The quantities
  used are exactly the deduction's (the same function, `amount_to_deduct`: an indivisible item, meaning an egg, can, tin,
  packet or stock cube, is rounded up to a whole one and everything else is exact; the same conversions), so a line shown as
  enough cannot come up short when cooked.
- **The demo fixture was not given amounts to look better.** Its staples are "1 bag" and "1 bottle", as a real pantry's are
  before anyone types an amount; improving the number by editing the fixture would misrepresent it.

**The lever that makes this worth more over time is entering amounts.** On 2026-12-14, 84% of the unchecked lines (330 of
395) were container rows with no amount ("1 jar", "1 bag"), and with the then 56-ingredient density table the recipe side
could be expressed for about 90% of matched lines, so entering every packaged item's amount was projected to move
coverage from about 19% to about 83%. Conversion has grown since (see "Where quantity tracking reaches"): measured on the
author's pantry on 2026-12-28, the share of matched lines that deduct went from 13% to 74% once the 45 rows that matter had a
container amount (Add Item takes one, and Edit can add one to an existing row). The test-session pantry built on 2026-12-30 (those 45
rows sized, in `test_data/demo_pantry_amounts.json`) measures the same effect on the demo: across 59 recipes cooked from one fresh
pantry each, 14% of matched lines deduct in the evaluation state (51 of 359) and 70% in the session state (253 of 359). The feature is a modest display today and grows with
every amount entered; cross-day demand, the next gap, is now tracked too ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #10), and binds on exactly the lines this section says can be checked.

### Where quantity tracking reaches

MealSight compares recipe amounts against pantry quantities wherever the units allow it, converting between a measure and a
weight only from a sourced figure (see the reversal below), and reports the rest as unchecked.

On a pantry with no container amounts entered that means roughly one or two ingredient lines per recipe (1.3 on average
across the demo fixture's cookable recipes, measured 2026-12-29). Most pantry rows are held the way people actually store
food ("1 jar", "1 head", "1 bag"), and nothing in those units can be compared to "200 g" or "2 cups" until a container
amount is entered for the row. The same boundary explains three behaviours that otherwise look like gaps: the sufficiency
display ("have 1 of 3") covers only the lines it can measure, cooking deducts only those lines, and cross-day depletion in
the meal planner binds on only a few ingredients per plan. All three widen as rows are given container amounts.

**Reversed on 2026-12-28: the decision to stay out of unit conversion.** This section originally said that closing the
boundary would mean unit conversion (density tables, assumed package sizes, count-to-weight estimates), that those are all
estimates which stack and fail silently, and that "telling someone they have 0.7 of the chicken they need when they have
plenty is worse than telling them it could not be checked", and it recorded the decision against doing it (written in
December, with the sufficiency display of 2026-12-14 and the cross-day depletion of 2026-12-21).

What changed it was measurement: on the author's pantry only 13% of matched recipe lines could be taken off it when cooked,
and nutrition could show a figure for only 126 of 250 recipes (7 of them complete) because bare counts and volumes had no
weight. What was decided instead is narrower than the original proposal: convert wherever a **sourced** figure exists, and
nowhere else. The sources are a weight the recipe line states itself ("1 (400g) tin"), a published density or volume weight
(the King Arthur ingredient weight chart and USDA FoodData Central SR Legacy), a USDA portion for a typical size, and a size
the user enters once per container. An estimate says so ("about N", "from typical sizes"), and where no figure exists the
line is still reported as not converted, now naming the unit (g or ml) in which a size would let it convert. What did not
change: nothing is invented. The flat figures that had no source (240/15/5 g per cup, tablespoon and teaspoon, and 100 g per
bare count) were removed, not kept.

Measured effect (2026-12-21, on the demo pantry with no container amounts; not re-measured since container sizes): adding
cross-day depletion tracking, which fixed a real bug where plans could be genuinely infeasible,
changed the demo plan's cookable count from 4 of 7 to 4 of 7. On that pantry the checkable lines in a 7-day plan are a
handful (lime, tomatoes, olive oil, cumin, flour), so the tracking is correct and rarely visible until someone enters amounts.

### Container sizes: what a row can hold and what deduction reaches

A pantry row is a count of containers ("1 jar"). It can also carry the size of ONE container and what is left across all of
them ("1 jar, 450 g, 322 g left"), always in grams or millilitres; the container count is then `ceil(left / size)` and drops
only when a container is used up. Cooking draws grams off what is left, so the sufficiency check, the receipt and the plan's
balance all talk about the same number.

- **A size says what a container holds, never what is left.** Saving or changing a size on a row that already has one leaves the
  amount left exactly as it was (refused, with nothing changed, if it no longer fits; a change of unit has to say what is left
  in the new unit). An earlier version reset a part-used container to full, which is why this is stated.
- **The size is asked for where its absence is felt.** A cook that cannot take a line off a row because the row has no size shows
  an "Amount in each" field in the receipt, offering only the units that would let the line convert; the Pantry page has a bulk
  "Set sizes" strip listing the rows that matter, with how many recipes each one affects. When a size exists but the line still
  cannot convert into its unit (harissa tracked in g against a line in tsp), the receipt names the unit that would (ml), and the
  Pantry edit form warns before a unit that cannot convert is chosen. It warns and never blocks.
- **The number that justified it:** on the author's pantry 986 of 1,293 matched recipe lines failed with "unit mismatch, no
  container amount", so 13% deducted. Of the 91 rows with no size, 28 are counted one by one (no size is needed) and 22 are
  containers no recipe line would use; 41 matter by that first count and 45 once cans, tins and packs, which are containers
  and do have a size, were counted. Sizing the top six took the share of lines that deduct to 44% and all 45
  to 74% (measured 2026-12-28; the 80% first projected assumed every row sized in grams, loose counts included, and was wrong).
- **Containers of different sizes are not averaged on screen.** Adding a 500 g bag beside a 1 kg one still keeps the true sum
  left, but the row stores one size and a count worked out from it, which describe no real container. A row built that way is
  flagged and shows only what is left; stating a size, or Replace, clears the flag. The proper model, a size per container, is
  logged ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #22). Amounts are kept on a 0.01 grid and a size has a floor of 0.1 g or ml.
  For the same reason, removing "1 of 3" containers takes an average share of what is left (a third of it), not a container's
  worth: a row that stores one average size cannot know what any one container holds.

### Indivisible items

What one cook takes from the pantry is one definition (`amount_to_deduct`), used by the cook, by the sufficiency check and by the
meal plan's shopping list, so the three cannot disagree. An egg is not cracked in half and the other half put back, and a tin or
packet is opened whole: an egg (and the other egg forms), a can, tin, packet or sachet, and a stock cube are **indivisible**, and
half an egg takes one egg. Everything else is exact: a quarter of a tomato leaves 4 3/4.

- **The test is the remainder, not the unit.** The question is whether the unused part survives as something in the pantry.
  Half a clove of garlic, half a slice of bread or a celery stick cut short is wrapped and kept, so deducting exactly that
  fraction is true to the kitchen; half a cracked egg or half an opened tin is not. That is why **clove, slice and stick stay
  out** of the set although they are countable (reviewed and kept as it was on 2026-12-29), and why the set is chosen by what
  the thing is (the egg family by name, a stock cube by its written name, a can or tin by its packaging unit), not by how it is
  counted.
- **Why it mattered:** at one serving 99 of the corpus's 114 quantified lines of this kind are fractional (92 recipes). A list
  that summed the fractions and rounded the total up said "1 tin" for four days of a tin, and each cook takes a whole one.
  Leftover days still count once, at the larger number of servings on the cook.
- **It cannot be created either.** Every path that writes a quantity (an edit, an add, "+0.25", a typed list line, stocking)
  refuses a fractional egg or can with the reason. A **photo sighting** is different: a photo that "sees" 1.5 packets of an item
  used whole records 2 (rounded to the nearest, half up, never below 1) and says so, rather than refusing the photo; a row with a
  container amount ignores the count, so it claims no rounding.

### Sourced reference weights

A recipe line that gives a count or a volume with no weight is weighed from a source or not at all. `pantry/reference_weights.py`
holds USDA FoodData Central SR Legacy portions (April 2018 CSV) for 36 of the 50 most common otherwise-unweighted ingredients,
each row with its fdc id, the portion text and a note, written by `scripts/build_reference_weights.py`; `pantry/volume_weights.py`
holds 62 rows read from the King Arthur ingredient weight chart or USDA by `scripts/build_volume_weights.py`: 41 from USDA (with
USDA's own wording) and 21 from the chart, each of which keeps only the number, the unit and a citation, not the chart's phrasing (a
test fails if that phrasing comes back; see NOTICE). A test checks that every row's grams appear in its wording. Where the two sources differ by more than 10% the USDA
figure is used, marked "typical", and the other figure is in the row's note. `pantry/line_weight.py` gives one weight for a line
(measured, from a density, or typical), and nutrition and the cook both use it. Size words ("large", "small") choose the portion.
What is left out is left out on purpose: herbs that are fresh or dried, salt by grain, and ingredients with no sourced record
(harissa, garam masala, brandy and others) stay unweighed rather than guessed.

### Unit words

What a unit word IS is decided in one place, `mealsight/units.py`: the alias table the recipe parser reads, one singulariser
(the same one ingredient names use), tin = can, and every plain-count word as one "count". Plurals and spelled-out forms
("boxes", "grams", "Tablespoon") therefore compare equal to their canonical unit. It replaced four separate copies of a blunt
"strip a trailing s" that turned "glass" into "glas", "boxes" into "boxe" and "bunches" into "bunche", and that made a pantry
row typed "2 bunches" unable to be drawn from by a recipe line saying "bunch". What a unit WEIGHS stays in `pantry/amounts.py`,
keyed by the canonical names. The web app reads the same data (generated from the Python tables), and a shared list of words is
tested on both sides; a scan of the backend fails if a second table of unit spellings appears. How a quantity reads beside its
unit ("1 bunch", "2 bunches") is made by the server, so no screen has a plural rule of its own.

### Where nutrition reaches

Nutrition is computable for 192 of the 250 recipes (measured 2026-12-29: 25 with every ingredient counted and 167 with a
figure that is a lower bound); for the other 58 the corpus gives too much of the dish as a bare count or a volume with no
known weight, so no figure is shown and the reason names the ingredients that could not be measured. That is a stated
boundary, not a defect: it is the quantity boundary above applied to calories. Before the 2026-12-28 work it was 126 recipes
(7 complete, 119 lower bounds, 124 withheld); the difference is the reversal recorded above.

No weight is invented: a line is weighed only from a source. In order of preference, a weight the recipe states
("2 (460g) Chicken Legs"); a measured mass, or a volume through a published density or volume weight (the 56-row density
table, and the 62-row `volume_weights` table read from the King Arthur chart and USDA); a count through a USDA portion for a
typical size (an onion, a clove of garlic at 5 g, a 400 g can), which is an estimate and is labelled "about N, from typical
sizes". A pinch and a dash are negligible by definition. A bare count with no sourced portion, a volume with no density, and
a `slice`, `bunch`, `packet` or `handful` are left out of the sum and out of the coverage count, and the coverage note says
so; `piece` and `stick` are weighed only for the ingredients a USDA portion exists for. There is no flat figure per cup or
per count any more (the old 240 g a cup and 100 g each were removed).

Three rules follow, each chosen so that a number is never more confident than its data:

- **A figure needs at least half the ingredients counted and no critical ingredient left out.** Otherwise it is withheld. Rosol,
  a chicken soup, summed to 6 kcal with its chicken left out; a caveat under that number does not stop anyone reading it.
- **A figure from only some of the ingredients is a floor, and reads "at least".** In the panel, the plan, the weekly grade, the
  text answer, the reasoning facts and the model's prompt (which is also told not to call the dish light). Only a recipe with
  every ingredient counted (25 of 250 on 2026-12-29; 7 before 2026-12-28) reads as a plain figure. The `low_carb` and `low_calorie` tags need every ingredient
  counted too, because a floor can show "at least" and never "at most".
- **Coverage is measured by ingredient line, not by mass.** A figure that passes the floor can still understate badly when a
  dropped line was a large part of the dish. Grilled Mac and Cheese Sandwich counts 10 of 14 lines (71%, measured 2026-12-29)
  and shows "at least 1,291 kcal" per serving, with its bread (16 slices), both cheeses (16 slices) and the salt
  unmeasured: the figure is true as a lower bound and says so, and the dish's real total is higher. (An earlier version of this
  paragraph quoted "at least 472 kcal" at 11 of 14 lines; that figure predates the 2026-12-28 parser fix, which had read
  "8 ounces (230 grams)" and "1 pound (455 grams)" as 8 g and 1 g.) A mass-weighted floor would need weights for every line, and the project
  weighs only what has a source.

## What the system refuses to claim

- **Nutritional restrictions are disclosed, not enforced:** low-carb, keto, low-sodium, low-fat and paleo. Measured over the
  whole corpus the estimates cannot support a filter (a baked-potato dish at 13 g of carbohydrate per serving, a tomato
  soup at 241 g; sodium from 6 to 33,192 mg). A filter built on that would look authoritative and be wrong, so the
  response states "NOT ENFORCED" instead. This is the correct call: a visible gap is safer than a confident error.
- **Halal and kosher are partial.** Pork and alcohol (halal) and pork, shellfish and meat-with-dairy (kosher) are excluded by
  ingredient. Slaughter and certification cannot be checked from a recipe's ingredient list, and the answer says so.
- **Allergen and ingredient-based diets are enforced**, against each candidate's ingredient list, because that data exists.
  The rule is simple: enforce what can be checked, state what cannot.
- **Cooking a recipe the pantry mostly cannot supply is asked about, never refused** (2027-01-02). When more than half of a
  recipe's ingredient lines are missing, "Cook This" first says "You are missing 9 of 11 ingredients. Cook anyway?", and
  logs nothing until the answer is yes; below that, a plain warning stands before the button. The bar is the matcher's own
  floor read the other way: the system calls a recipe cookable at 50% coverage or more, so a recipe with more than half
  missing is one it would not have suggested. Exactly half is not "mostly". The pantry does not know everything someone
  owns, so refusing would be worse than an over-logged meal; the receipt afterwards says what came off and what was
  missing.
- **"What can I make?" on the Pantry page asks what the whole pantry can cook** (2027-01-02), by the matcher's own
  rule, ranked by how much of each recipe the pantry covers. It used to score what fraction of the pantry a recipe used,
  which falls as the pantry grows: on 103 items the best recipe scored 0.107 against a bar of 0.6, so a realistic pantry
  found nothing. The old scoring is still right for a short list ("recipes using onion") and is kept for that.

## Evaluation limitations

These are choices about how the suite was built. Full detail is in [EVALUATION.md](EVALUATION.md) section 6.

- **The pantry fixture is one pantry** (78 of 250 recipes cookable, re-measured 2026-12-31; 73 on 2026-12-29; all the recorded scores were measured on it); about twenty of Dimension 2's thirty original
  recommendations came from the same six recipes.
- **Dimension 2 was re-baselined after the fact.** The first run scored 20/30 with 0 violations. Three expectations were then found to
  be wrong against the pantry and corrected, one changed by design, and the pipeline changed too. Original values are kept, but 20/30
  to 55/55 is not a blind result, and it is reported that way.
- **The vision benchmark and production use different prompts.** The benchmark used a pipe-delimited output; production uses
  a JSON variant. They were never compared directly, so Dimension 1 measures a near neighbour of what ships.
- **Expectations are hand-derived.** That keeps them independent of the system under test, which is the strength. The cost
  is coverage: 15 to 55 cases per dimension, so one case moves Dimension 4 by 0.067.

## How ratings shape recommendations

Four deliberate choices (2026-12-12). A rating of a specific recipe changes that recipe's ranking, through the same
shrinkage the cuisine scores use, so one rating is weak evidence.

- **Asymmetric.** A dislike subtracts up to 0.40 from the ranking score and a like adds at most 0.10. Recommending a
  disliked meal costs more than missing a loved one, and a loved dish cooked this week must never outweigh its own
  exact-repeat penalty (0.10). One 1-star rating is -0.10: it breaks ties and near-ties and does not ban.
- **No time decay.** Taste is stable, and a penalty that quietly expired would bring a disliked dish back months later
  with no explanation. Re-rating the meal is the correction.
- **Never a hard constraint.** It is a ranking term applied after the dietary, avoid and dislike filters, so it cannot
  bring back anything a constraint removed, and it is far below the missing-critical-ingredient penalty. A recipe rated
  badly is still recommended when nothing else can be cooked, and the Taste row says so.
- **A guard on the reasoning step.** The model may not choose a recipe the user rated 1 star over a cookable one they did
  not. The ranking already pushed it down, and the model overriding that is the Dimension 4 d4_13 failure pattern.
- **User data stays out of the corpus.** `recipes.average_rating` and `recipes.times_recommended` are reference-corpus
  columns and are deliberately unused. Ratings live in `user_intelligence.db`.

## What a meal plan promises when it cannot be filled

- **Two different shortfalls, kept apart.** A day can be *unfilled* (no recipe passes the diet, time and avoid filters, or
  the protein cap and cuisine-adjacency rules ran out), or *filled but not cookable* from the pantry (it needs shopping).
  The first is fixed by changing settings; the second by buying. A plan reports both, never one as the other.
- **Partial is a 200, not an error.** The response carries what was filled. A 422 (`plan_unsatisfiable`) is kept for a
  request where not one day can be planned. Its body lists the single changes that would give a plan, each *tried* (the
  pool is rebuilt and the schedule re-run), so none is a guess. An empty list means no single change helps. Combinations of
  two changes are not searched.
- **Impossible vs possible-if-you-shop.** Shopping never unlocks an unfilled day: the corpus filters are pantry-independent.
  Shopping only changes how many filled days are cookable now.
- **The shopping delta is minimal, not the full list.** `matching/unlock.py` repeats the what-if explorer's own ranking
  (tick the top missing ingredient, ask again) until every planned recipe is cookable. "Cookable" is the matcher's
  `can_cook`, which tolerates up to a third of lines missing, so this list is roughly half the plan's shopping list.
  Greedy, not optimal (set cover); each step names what it opens.
- **Variety across plans is a nudge.** A recipe cooked (28 days), shown in a plan (28 days) or recommended (14 days) loses up
  to `0.15` of score, fading linearly, and weighted 1.0 / 0.6 / 0.4. A dish the user rates highly is exempt. A dish that the
  pantry makes cookable while the alternatives need shopping still wins: the penalty (at most 0.15) is smaller than the
  ingredient-match term (0.5), by design. The constant is `VARIETY_PENALTY_WEIGHT`; it was not tuned to any benchmark.
  "Planned" sightings live in the browser (a plan the user did not cook is not in `meal_history`).
- **Skip days are offered only on strong evidence.** At least 20 cooked meals across at least 5 calendar weeks in the last
  56 days, and a weekday with no meal at all (chance of that for a random cook with 20 meals: ~4.6%). `cooking_patterns`
  cannot be used for this: it keeps counts per (weekday, hour) with no dates, so it cannot say how much history exists.
  Accepting an offer is the existing "Remove" (a day off); declining changes nothing.

## Leftovers, and what the weekly nutrition figure claims

- **Leftovers are a planning construct only.** A "leftover" day has nothing to cook and nothing to buy; the day it eats
  from cooks `servings x (1 + leftover days)`. Nothing is written to the pantry or meal history for a leftover day, and the
  user is never asked to report eating them. If they are not eaten the plan was wrong and nothing can know; nothing
  downstream depends on it, and the UI says so on both days.
- **Only the user asks.** The planner never proposes it ("Cook once, eat twice" is a button on a cooked-from day). One cook
  covers at most three days (the cook plus two leftover days, within three days of it): longer is a food-safety call the
  planner will not make. No chains.
- **The source day goes away.** Removed: its leftover days become ordinary cook days and the plan says so. Swapped: the new
  recipe cooks the same doubled servings and the leftover days follow it. Cooked: the cook is logged at the doubled servings
  (the form defaults to them), so the existing servings-aware deduction takes double from the pantry, containers included;
  the leftover days stay. A leftover day converts back with "Cook this day instead".
- **Weekly nutrition is graded, not summed blindly.** `calculate_nutrition` is per serving with a per-recipe ingredient
  coverage. A week is one serving per EATING day, so a leftover day counts again but is not a second cook. Every day complete:
  totals. Average ingredient coverage at least 75%: totals shown as "at least". Below that: no weekly figure, only the average
  of the days that are complete, labelled. Real corpus (2026-12-29): 25 of 250 recipes have full coverage, 167 more have a figure that is a
  lower bound, and 58 have no figure (7, 119 and 124 on 2026-12-27); a day with no figure counts as no data, so a week with several of them has no weekly figure
  and the plan names the ingredients that could not be measured. Done days are included (their nutrition is looked up); a removed recipe counts as no data.
- **Export has no dependency.** Print uses the browser's print dialog (which can save as PDF) and a small `@media print`
  rule; copy uses the clipboard API with a hidden-textarea fallback. The shopping list copies as plain `[ ] item - amount`
  lines by store section, with ticks as they stand.

## Where plans and lists live

- **Meal plans live in the browser's localStorage, not on the server.** The app has no authentication, so a server-side plan
  would be shared across every visitor, as the grocery list already is (see the first row of the table at the top). Keeping the
  plan in the browser keeps it one person's. The cost is that a plan does not follow the user to another browser.
- **The grocery list is shared across all visitors of the demo.** There is one list on the server and no per-user isolation, for
  the reason given in the architecture table.
- **A purchase is recorded with the need it answered.** Stocking a line records what it needed at that moment, and a later
  sync compares what the pantry holds with what the plan now needs: bought 2, now need 4, and the line comes back as 2 (the
  shortfall). Where the two amounts cannot be compared (a line with no quantity, or a unit the pantry row cannot be measured
  in) the line stays answered while the pantry still holds it. A ticked line whose quantity grows is also marked.

## Answers on a plan's grocery list

A plan's list is rebuilt from the plan every time it is synced, and the user does things to it in between: buys a line (it
goes into the pantry and leaves the list) or takes a line off. Each of those answers a specific need. **A record answers that
need and lapses when the need changes**, so a line is not silenced for good by something said about a different amount.

- **Records.** Stocking or marking a line bought records a "bought" answer; removing a generated line records a "declined" one.
  Each stores what the line needed at that moment. One decision, for both kinds, says on the next sync whether it still applies.
- **A declined line returns** when the plan's need for it grows (comparable unit, past the grid) or when it left the plan and
  comes back. It comes back with the plan's own number, not that number less what was declined: the user declined the earlier
  need, not part of this one.
- **A bought line returns** when the pantry row that answered it is gone, or holds less than the plan needs: 100 g of a 500 g line
  returns as 400 g, "bought 2, now need 4" as 2. A shortfall below 0.01 g (1/16 for a count) is noise and never brings a line back.
- **Whether a purchase is already counted depends on when the plan was worked out.** The plan carries `evaluated_at`. If that is
  later than the purchase, the quantity on the line is already net of it and stands. If it is earlier, or **unknown, the purchase is
  treated as not counted**: overstating a need costs a purchase, understating it costs a meal, and old clients and tests must land
  on the safe side.
- **What cannot be compared falls back, never to a guess.** A line with no quantity, or one the pantry row cannot be measured
  against, stays answered while the pantry still holds it (bought), or until it leaves the plan and returns (declined). A record
  made before records stored a need behaves exactly as it did.
- **A line two things want is one line.** A kept recommendation's line is dismissed on removal only when the plan also needs the
  ingredient: removing it then declines the need the user can see, the plan's included. A line only the kept recommendation
  wants is not dismissed for the plan.
- Stocking the same line twice is a no-op, not an error, on a plan's list and (since the pantry holds it) on a recommendation's.
  Stocking a line only partly (100 g against 500 g) still removes the line and brings it back at the next sync; keeping it on the
  list with the remainder is scheduled ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #24).
- At most one list is active, enforced by the schema; superseded lists are pruned (the newest 10 replaced, and the newest 10
  recommendation lists).

## A requested cuisine is answered or refused, not swapped

"I want something Mexican" returned a Polish pancake dish. The profile left one Mexican recipe, it could not be cooked from the
pantry, and the search then dropped the cuisine to find something cookable; Mexican's contribution to a ranking score cannot
outweigh ingredient match. **A cookable dish of the wrong cuisine is a non-answer**: the user asked for a category, and the honest
replies are the dish they asked for or a statement that it cannot be made, never a different dish presented as the result.

- A cuisine the user TYPED OR SAID is a categorical constraint and is honoured: the closest dish of that cuisine, what is missing,
  and the shopping list, plus one dismissible line offering the best cookable dish of any cuisine ("if you'd rather eat than
  shop"), which is information, not the answer. Numeric limits (cook time) still stretch, with a disclosure. The meal type is the
  system's own guess from the clock, so it is still dropped when nothing fits.
- A profile's favourite cuisines only seed a ranking score; they are never a request.
- "About your request" says which situation applies, in three different ways: the cuisine exists but nothing of it is cookable
  (with how thin the pool is: "only 1 of 250 recipes is Mexican and fits your dietary profile"), the cuisine has recipes but none
  fits the dietary profile ("8 of 250 recipes are Jamaican, but none fits your dietary profile"), or the collection has none
  ("no Peruvian recipes"). The first two keep the cuisine; for an empty one there is nothing to honour and the page says so.
- A **region** (North African, Mediterranean, Middle Eastern, South Asian, East Asian, Southeast Asian, Latin American, Nordic,
  Caribbean) is satisfied by any cuisine within it, never the reverse (a request for Tunisian is not satisfied by Moroccan).
  Regions are defined over the same keys as the cuisine families, not a second table, and some cuisines belong to none (British,
  Canadian, Irish, Kenyan, Netherlands, Polish, Russian, United States).
- **Not done:** a named DISH ("classic cheesecake") is not a search filter; name matching needs every word to match, so it is
  disclosed in the audit and not enforced.

## Dietary tags: remove rather than assert

A recipe carries `vegetarian`, `vegan`, `dairy_free`, `gluten_free` or `nut_free` only when its ingredient list does not
break the restriction and nothing on it is known to be unverifiable. The tags are derived from one lexicon
(`mealsight.matching.diet`), the same one that filters substitutes and checks what-if ingredients. A tag that is absent
means "not verified", not "violates": a recipe is shown less often, never wrongly.

- **Where an ingredient's provenance cannot be verified, the tag is removed, not asserted.** This covers mincemeat, Christmas
  pudding, shortening and red wine jelly. Wrongly excluding a recipe costs one dinner option; wrongly including one fails the user's actual requirement.
- **Generic rennet cheese stays tagged vegetarian; the named DOP cheese does not.** Whether a generic "parmesan", gruyere or
  stilton was set with animal rennet cannot be read from a recipe, and treating all of it as meat would empty the vegetarian
  corpus, so the common convention holds (decided 2026-12-26). Parmigiano-Reggiano is a different kind of fact: its DOP rules
  require animal rennet, so there is nothing to be uncertain about and it is not vegetarian (refined 2026-12-27, not
  reversed). As cheese it is also dairy, which the lexicon had missed: Spicy Arrabiata Penne carried `vegan` and `dairy_free`
  with Parmigiano-Reggiano in it.
- **Plant-based foods named after dairy are not dairy** ("almond milk", "coconut cream", "peanut butter", "butter beans",
  "custard powder"), so plant milks are offered to dairy-free users and earn the tag. Nut-free is a separate question and still
  catches the nut milks.

### Known-ambiguous ingredients suppress a tag (2026-12-27)

An ingredient the lexicon does not recognise blocks nothing. That is deliberate and stays: treating every unknown as a
violation would strip almost every tag and leave the filters with nothing to filter. But a small set of ingredients are known
to come in a compliant and a non-compliant form, with the recipe not saying which. Those **suppress** the relevant tag instead
of permitting it. The case that found it: Rocky Road Fudge earned `dairy_free` because its only dairy-looking ingredient was
peanut butter, while its chocolate chips are often milk chocolate.

**The decision is the line, not the list: suppress a tag where the non-compliant form is common, and keep it where the
compliant form dominates.** The same argument that keeps generic rennet cheese vegetarian (a convention most people following
the diet accept) keeps the ingredients below it unlisted.

What is listed, and for which tags:

| Family | Suppresses | Why |
|---|---|---|
| Chocolate (chips, dark, plain) | dairy-free, vegan | often milk chocolate or milk fat |
| Naan | dairy-free, vegan | made with yogurt or milk |
| Flour tortillas | dairy-free, vegan, vegetarian | lard or milk |
| Shortcrust pastry, pie crust | dairy-free, vegan, vegetarian | butter or lard |
| Puff pastry | dairy-free, vegan | all-butter (lard is not the puff tradition) |
| Stock cubes, bouillon, stock powder or granules, gravy | dairy-free, gluten-free | processed; commonly wheat or lactose |
| Wine, beer, cider, sherry and the other fermented, fined drinks (not vinegar) | vegan | animal fining agents |
| Curry paste | vegetarian, vegan | shrimp paste |
| Digestive biscuits, caramel, toffee | dairy-free, vegan | butter, milk |
| Enchilada, barbecue and duck sauce | gluten-free | wheat |

Scopes are per family on purpose, and each follows the convention the community behind that tag actually uses, the same
structure as rennet cheese staying vegetarian and bone-char sugar staying vegan:

- **Wine suppresses vegan, not vegetarian.** Wine, beer and cider are clarified (fined) with isinglass, gelatin or casein.
  Vegan standards care about that ("vegan wine" is a marketed category, and directories exist to look it up); vegetarian
  standards generally do not. So a recipe with white wine loses `vegan` and keeps `vegetarian`. The row covers *fermented* drinks
  (wine, champagne, prosecco, sherry, vermouth, marsala, beer, ale, lager, stout, cider, and the rice wines sake and mirin).
  **Distilled spirits are not listed**: brandy, rum, whisky, vodka, gin, tequila and liqueurs are not fined, because
  distillation leaves the fining agents behind, so they suppress nothing (halal's alcohol rule is separate and still lists
  them). Sherry is on the list because it is a fortified wine, which is fined.
- **Flour tortillas, not corn.** The lard and milk concern is flour tortillas. Corn tortillas are masa, water and lime, so a
  corn tortilla keeps every tag. A tortilla whose form the recipe does not state is not suppressed either: an unknown form
  proves nothing, the same rule as any unrecognised ingredient.
- **Shortcrust and pie crust also suppress vegetarian; puff pastry does not.** Lard is the shortcrust and pie-crust tradition. Puff
  is made with butter or vegetable shortening, so it is a dairy and vegan question and not a vegetarian one. **Naan** likewise
  suppresses dairy-free and vegan only (yogurt or milk, not lard).

An ingredient that states its own compliance ("vegan butter", "gluten free stock cube") is not suppressed for what it states.

**Stock is scoped by form, not flavour.** Cubes, bouillon, powder, granules and gravy are processed products that commonly
hold wheat or lactose whatever the flavour, so "chicken stock cube" and "vegetable stock cube" are treated alike. Plain
"chicken stock" or "vegetable stock" may be homemade and is not listed. (An earlier scoping listed "vegetable stock" but not
"chicken stock", which was an inconsistency by flavour; the form rule removed it and shrank the row from 15 recipes to 7.)

**Deliberately not listed, because the compliant form dominates:**

- *Plain bread, breadcrumbs, baguette, pita, buns and muffins* are usually dairy-free. Naan is the exception, which is why it
  alone is listed.
- *Pasta and noodles.* Dried pasta is usually vegan. Only fresh and egg pasta contain egg, and the recipe does not say which.
- *Filo* is flour, water and oil.
- *Refined sugar.* Bone-char filtering is ignored by most vegan standards, the same convention argument as rennet.
- *Cocoa and cacao, dried spices, oils, plain and rice flours, rice noodles, vinegars, plain stock.*
- *Generic rennet cheese*, which is a recorded convention (above), not an ambiguity.

**What it costs.** Against the corpus with no suppressors, the listed families suppress 22 tags on 18 recipes and add none:
vegetarian 98 to 96, vegan 20 to 18, dairy-free 105 to 94, gluten-free 100 to 93, nut-free unchanged at 220. Tag totals now are
vegetarian 96, vegan 18, dairy-free 94, gluten-free 93 and nut-free 220: 521 tags, from 546 before the suppressors (546 = 521 +
the 22 above + 3 that correcting Parmigiano-Reggiano removed from one recipe, Spicy Arrabiata Penne).

**Rows were narrowed as the corpus showed their cost.** The list started wider and was cut back in four passes on the same day,
and the history is worth keeping because it shows where the line lands. First pasta, refined sugar, filo and all plain bread
came off: a recipe called Vegan Lasagna lost `vegan` because of its lasagne sheets, and Ratatouille and Gigantes Plaki lost it on
sugar alone. A row that strips the tag from a recipe named after it is the clearest sign the line is in the wrong place. Then
corn tortillas came out of the tortilla row (Chickpea Fajitas had lost `vegetarian`), distilled spirits out of the wine row
(Budino Di Ricotta and Classic Christmas pudding had lost `vegetarian` on rum and brandy), and `vegetarian` out of the wine row's
scope (Christmas cake on sherry, and three recipes with white wine, on a fining agent vegetarian standards generally ignore).
Last, `vegetarian` came off puff pastry (Tarte Tatin and two other recipes), because lard is the shortcrust tradition, not
puff. Each removal followed the same test: is the non-compliant form actually common for the people this tag is for?

**What still looks over-cautious, not changed.** Stock cubes are the largest remaining row (7 recipes) and the pastry row now
covers only the lard cases. The last narrowing, puff pastry off `vegetarian`, restored Tarte Tatin, Pear Tarte Tatin and Fruit and
Cream Cheese Breakfast Pastries. Each row is a line in `SUPPRESSORS` in `diet.py`, so narrowing one is a one-line change followed
by a retag.

**What suppression is not.** It only withholds a tag. It is not a violation, so a photographed naan is never reported as
"conflicting" with a vegan restriction, and the what-if explorer says "it cannot be confirmed vegan", not "it is not vegan".

## Ingredient names: digits are allowed

- **A purely numeric string is accepted as an ingredient name.** This is deliberate. A rule that rejected digits-only names would
  also reject real ones: "00 flour" and "7UP". The cost is that a mistyped quantity such as "123" is stored as an ingredient
  instead of being refused. Accepting it is the smaller harm, so it is accepted.

## Ingredient names: what the match key changes, and what it refuses to change

Every ingredient name (a typed item, a photo's label, a recipe line) becomes a **match key** by `normalize_ingredient`. The key is
what matching, the pantry's unique index, the synonym table and the nutrition table compare; the name as typed is kept beside it
(`display_name`). Defects in the key are defects in everything built on it, so it is measured against the corpus each time it
changes (KNOWN_ISSUES #30 and #31).

**What it does to a name.**
- **Accents fold** (NFKD, combining marks dropped, ß æ œ ø ł đ mapped) before lowercasing: "Crème fraîche" and "creme fraiche" are
  one ingredient. It used to turn each accented letter into a space (`cr me fra che`), and "açaí" became nothing. Letters of other
  scripts are still refused. The fold table, the lists below and the key pattern are hashed into the evaluation's provenance; the
  hash used to cover the word lists but not the rule, which is why the damage went unnoticed.
- **A vulgar fraction is a quantity and is dropped** ("½ avocado" is "avocado"). A first version of the fold turned it into "1 2".
- **An apostrophe joins and an ampersand is "and"**: "Hellmann's" is `hellmann`, not `hellmann s`; "Mac & Cheese" keeps its "and".
- **Words that only end in s are not plurals**: verbs and hedge words ("looks", "seems", "contains"), "citrus", "status", "swiss",
  every word ending in -us. "chillies" is "chilli" and "cookies" is "cookie" (they used to be "chilly" and "cooky", which no longer
  agreed with their singulars), and "cheeses" is "cheese".
- **Stripping a container word leaves no dangling preposition**: "strawberries in container" is `strawberry`, not `strawberry in`.

**Who it hurt, and who was blamed.** The damage reached almost nothing in the corpus (two ingredient names carry an accent, and one
recipe, Lamb Rogan josh, could not match "Tomato Purée") because recipe text is ASCII; it lived in what people type and what a
vision model writes. The test-session pantry rewrote eight names as "garbled vision output"; **five of the eight were the pipeline's
own damage, broken three ways** (accent stripping, "looks" becoming "look", container stripping), and only three were the model's
("yogurt or dairy product champlain", "meat unspecified type", "nut unspecified type"). The model wrote "Meat looks like ham or
pork" and the key broke it in transit. A safety net (`pantry/name_repair.py`) recomputes a stored key from what was typed at
start-up, cheap and idempotent, and reports a collision between two real rows instead of merging them.

**Modifiers: which words change the food.** For each word the test is whether someone holding the plain item could cook the
recipe. Butter for "unsalted butter": yes. Apricots for "dried apricots": no.
- **Stripped (the plain item cooks it):** salted and unsalted, skimmed and semi-skimmed, full-fat, low-fat, reduced-fat, fat-free,
  free-range, extra virgin, organic, potato varieties (charlotte, floury, waxy, maris piper, russet, yukon); and, as before,
  fresh, chopped, minced, diced, whole (milk), plain (flour, yogurt), frozen (peas), dried (oregano, thyme), ground (cumin).
- **Kept, as protected terms (a different ingredient):** frozen yogurt; dried apricot, fruit, cranberry, fig, mango, tomato and
  mushroom (and sun-dried tomato); ground almond, hazelnut, walnut, pecan and ginger; plain chocolate; whole wheat; hot chocolate
  and hot pepper; salted cod.
- **Calls that could go either way, decided:** smoked salmon stays a separate product (nobody poaches it); "ground beef" and
  "minced beef" stay "beef" because in this corpus "beef" stands for mince; raw and cooked prawns are a real distinction this
  corpus does not exercise, so both strip; ground ginger is linked to ginger in the specificity rules (`GENERIC_PARENT`) instead
  of being protected outright, because 11 of the corpus's 24 "Ginger" lines are in teaspoons, so a spice jar cooks them (fresh
  ginger only partly satisfies a line that wants ground). Protecting it outright cost 25 ginger matches; the link recovers them.
- **Nutrition keeps what matching drops.** Unsalted butter has 11 mg of sodium per 100 g and salted 643; semi-skimmed milk 46 kcal
  and whole 61. `nutrition_key` keeps salted, unsalted, skimmed and the fat phrases, and the nutrition table is looked up under it
  first; two names that share a key resolve to the plainly named entry. The volume-weight chart is keyed by the matching key.
- **An expiring item counts as used by a recipe that holds a finer form of it** ("chicken" expiring, "chicken thighs" in the
  recipe): a partial match is still cooked with the item.

**Measured (all 250 recipes, old code and corpus against new, on the eval pantry):** 10 match scores move, all up; one cookability
flips (Salmon Eggs Eggs Benedict, 77 to 78 cookable); three recipes lose a duplicate butter line the seed-time dedupe now
catches (Apple Frangipan Tart, Salmon Eggs Eggs Benedict, Strawberry Rhubarb Pie), which is a corpus change (new digest
`2ff594d98f58`).

## What counts as a recipe's protein

**One function** (`matching/recipe_protein.py`) answers "what is this dish made around" for the Taste insights page, the repetition
check, the learned protein preferences and the meal plan's cards and weekly cap, so they cannot disagree. Before it, six places
picked or used a protein from one shared word list (two for users, the stored ingredient importances, the request vocabulary, the
pantry's category guess and the frontend's icon choice), and the two that named a protein for users agreed only by accident.
Egg was the answer for **63 of 250 recipes (25%), including 41 of 60 desserts**; it is now 7. The same list also read "Egg Plants" as
egg, took chicken from a chicken stock and fish from fish sauce (11 recipes), and could never match beans, lentils or chickpeas
(its terms were plural, and names are singularized before they are compared: 19 recipes got no protein at all).

**The rule.** In order: an animal protein or tofu, tempeh or paneer (the first named, in ingredient order); a legume (chickpea,
lentil, a bean that is not a vegetable or a flavouring; green beans, vanilla and coffee beans are not legumes, a kidney bean is
not an organ); and **an egg, only when the recipe is not a dessert, has no baking signature (flour together with sugar or a raising
agent) and has nothing else to be the protein.** Otherwise the answer is "no protein identified", not a guess. The reason is that
nothing in an ingredient list tells shakshuka from a cookie by quantity (24 eggs in kafteji, 4 in shakshuka and in a cake) or by
position; the recipe's category and its baking signature are what differ. Stocks, sauces, pastes, cubes and powders never name
a protein.

**What it gives.** Egg stays for Shakshuka, Chakchouka, Spanish Tortilla, Kafteji, French Omelette, Provençal Omelette Cake and
Flamiche. 84 of 250 recipes have no protein identified: the 60 desserts, 21 dishes that genuinely have none (vegetable, pasta and
cheese, dough), 2 that were missing a term (pilchard, "doner meat", since added) and 1 whose corpus entry contains no egg. A
single distinct protein shows a sentence ("chicken made up 100% of your meals") and no variety number, since evenness over one
protein is 0/0 and 0.00 read as "measured and poor".

**Deliberately not changed.** `assign_importances` (the stored critical/important/optional) borrows the same list, and egg
genuinely IS critical to a cake: it answers "what is essential", not "what is the protein". Changing it would move the corpus hash.
`matching/protein.py` (request matching and dietary groups), the pantry's category guess and the frontend's protein icons keep
their own lists.

## What a kitchen is assumed to have

`matching/assumed_available.py` holds two sets. **Tap water and ice** are not a purchase at all: matched, hidden from the
shopping list, never mentioned. **Salt, pepper and plain cooking oils** (olive, vegetable, sunflower, rapeseed, canola, "oil")
are matched too, because a recipe blocked only by salt is not blocked, but they are **said**: a recipe that leans on one shows
"Check you have: olive oil", and the match records which lines it assumed (`assumed_staples`). Flour, sugar, butter, baking
powder and the spices are not assumed: a flour dough is its flour, so assuming it calls a recipe cookable that is not, and a wrong
"you can cook this" is worse than a missing one. Flavouring oils (sesame, truffle, peanut) and "salt cod" are ingredients, not
staples. The measured size of the question: one photo of a fridge shelf makes 0 to 2 of 250 recipes cookable as it is, 1 to 3 with
salt, pepper and oils assumed and 2 to 7 with every one of the 22 staples the grocery list knows. So the staples rule buys a
result or two per photo, not a different outcome; a shelf does not hold a recipe (next section).

## The first run: what a newcomer is shown

The home page opens on what the app does ("Photograph your fridge, say what you have, or describe what you are craving...") and
the three inputs; setup (allergies, diets, dislikes, how you cook) is a dismissible card under them that says what skipping
costs ("Without it, recipes are not filtered for allergies or diets"), not a screen in front of them. After a photo, a "From your
photo" card says what the pantry held before ("empty"), how many items the model read, and every item added or changed, with a real
button to the Pantry page. **The cupboard prompt** ("A fridge shelf alone rarely covers a whole recipe. Photograph your cupboard
too, or add what you keep in it...") appears only when the run read a photo, **two or fewer recipes are cookable, and the pantry
holds 30 items or fewer**: a stocked pantry that finds nothing has a different reason, and the advice would be wrong for it. A
result that found a closest recipe says "Nothing you can cook yet" and links it (`No match this time` is kept for a run that found
nothing); an empty pantry is named as the reason and the long ingredient list is tucked away; the recipe page reads the pantry and
says what is missing before its Cook button, and its receipt says "Nothing came off your pantry" when that is the truth. Every count
beside a name or a unit comes from one rule (`utils/plurals.py`, mirrored in `src/lib/plurals.ts` over shared test vectors), so
"1 Tomatoes", "2 pieces → 1 pieces" and "3 item(s)" cannot come back. The Pantry page has a search box and the add form at the top.

## A fresh checkout has to start

A clean clone could not start the app, and the README path had effectively never been followed from nothing. Walking it in a copy
with no `data/` found: the grocery migration ran before the pantry tables existed and three servers creating the same new
database files at once failed with "database is locked" (startup now creates the three databases in order first);
`.env.example` held bare names without `=`, so the copy the README says to make failed with "Missing required environment
variable(s)" even for the offline seed (it now has `NAME=replace-me` values, and any text is enough to start, seed and browse);
a seed that failed printed its traceback and then hung the terminal because an open connection kept the process alive (closed in
`finally`); the README said the demo pantry has 90 rows; and `reset_demo_pantry.py` refuses to run while **any** uvicorn or
MealSight process is running on the machine, which nothing said. All named in the README or fixed (KNOWN_ISSUES #33). The Docker
and Render path was not walked.

## The shopping-list overlap measurement

The planner's overlap term (prefer recipes that share ingredients with what is already being bought) is meant to reduce the
number of distinct things to buy. `scripts/measure_overlap_effect.py` measures it: the same plan is scheduled twice, term on and
term off, through the real `generate_meal_plan` and the real recipe corpus, and `total_distinct_ingredients` is compared.

**The condition it measures:** four pantry states built from the demo fixture (the full pantry, every second row of it, every
fourth row of it, and the full pantry with 15 items due in 1 to 3 days), five constraint sets (none, vegetarian, gluten-free,
at most 30 minutes, vegetarian and at most 30 minutes) and plan lengths of 3 to 7 days: 100 scenarios, each scheduled twice,
from an empty meal history with every date pinned. It makes no provider calls.

**The headline is the pooled reduction: 3.4% fewer distinct ingredients** (1,333 with the term against 1,380 without), and re-measuring
on other pantry states and histories gave anywhere from 3.4% to 7.7%. **The median is 0%: the
typical plan sees no change.** The term helped in 35 scenarios, changed nothing in 41 and made the plan worse in 24, so the
effect is small and its sign varies with the pantry and the plan length.

**No mean is quoted.** An earlier version averaged the per-scenario percentage, and a plan that needs 1 ingredient instead of 3
scores -200%, so a few tiny denominators dominated the average. The pooled total, which is what a shopper would actually buy,
does not have that problem. The scenarios share one corpus, one history and one date, so they are not independent and no
confidence interval is claimed.

**These figures supersede the earlier 4.4% (125 scenarios, December 22) and the "about 22%" before it, which is retracted:** it
came from one 5-day plan on a pantry that no longer exists. The December 22 figures also predate the freshness scaling and the
water fix, both of which change distinct-ingredient counts by design, so they are not a like-for-like comparison with the
current ones.

## Features that are present but shallow

- **`cooking_skill` and `budget_sensitivity` are stored and have no code effect.** They reach the model only as a line of prompt
  text. This is a limitation, not a choice: nothing in ranking or filtering reads them.
- **The reasoning step could override a correct freshness ranking, and the recorded run shows it not doing so.** Dimension 4's d4_13
  is the case: the ranking put Mince Pies, which uses the expiring butter, first and the model chose Pancakes, which does not. It
  failed in all 7 recorded runs from 2026-11-06 to 2026-12-11 and in a 2026-12-26 dinner-hour re-run, and passed in all 5 runs
  since (the 16:20 full run, three pinned repeats and the recorded run). The cause of the change is not established. How far the final
  choice may depart from the ranking is still not decided; the guard against choosing a recipe the user rated 1 star (above) is a
  narrow answer to one version of it.
