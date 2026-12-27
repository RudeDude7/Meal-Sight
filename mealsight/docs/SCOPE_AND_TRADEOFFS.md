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

- **A recommendation takes about 62 seconds, almost all of it waiting.** The free tier allows 2 requests and 40,000
  tokens per minute (measured from response headers), and one run makes several model calls. The pipeline spends that
  time on a visible countdown rather than failing.
- **Dimension 1 fails at 0.5478 against a 0.60 threshold, and the threshold was kept.** It was set against
  `mistral-medium-2505` (mean F1 0.64). The provider retired that model and the medium tier is unavailable on this
  account's free plan. Lowering the bar to fit the replacement would turn a measured result into a pass by definition.
  CI gates on regression instead, so the failure is recorded and cannot get worse unnoticed.
- **A paid tier removes the rate-limit wait. This was a cost decision, not a technical limit.** The account has a $10
  monthly allowance with pay-as-you-go disabled, so the project cannot incur charges. A full evaluation costs about
  4 cents of tokens; throughput, not money per run, is the constraint. Whether a paid plan would also restore the
  medium vision tier, and so clear the 0.60 threshold, has not been tested.

## Data scope

- **250 recipes from TheMealDB.** Enough to exercise matching, ranking and refusal; far from a general corpus. The data is
  British- and international-leaning, which also shapes the dietary tags (see KNOWN_ISSUES #1).
- **The demo pantry is one pantry.** It is real photo output (kept uncurated, vision noise included), hand-added
  oils, salt and spices, and a hand-added `kitchen_basics` section of what a typical kitchen holds (eggs, rice, pasta,
  stock and so on); 73 of 250 recipes are cookable from it under the gap rule (68 before water and ice stopped being treated as shoppable; the older "9 from the photos and spices alone" was measured before that change and has not been re-measured).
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
  demo fixture: of 491 matched lines in the 68 recipes that were cookable when this was measured (2026-12-14; the demo pantry now has 73 and the split has not been re-measured), 19% checkable, 80% not. On a real pantry 36% of the lines
  in its cookable recipes, 50% across the corpus. Blocking the one recipe that is measurably short while a dozen
  unmeasurable ones pass would look rigorous and be selective.
- **Unknown passes, visibly.** "Quantities not checked for 4 of 6 lines you have" is always shown, with the reason per line.
  Treating unknown as failing would leave 0 of 68 demo recipes cookable. The quantities used are exactly the deduction's
  (same scaling, countables rounded up, same conversions), so a line shown as enough cannot come up short when cooked.
- **The demo fixture was not given amounts to look better.** Its staples are "1 bag" and "1 bottle", as a real pantry's are
  before anyone types an amount; improving the number by editing the fixture would misrepresent it.

**The lever that makes this worth more over time is entering amounts.** 84% of the unchecked lines (330 of 395) are container
rows with no amount ("1 jar", "1 bag"). The recipe side can already be expressed for about 90% of matched lines (83% with
the current 56-ingredient density table), so if every packaged item carried an amount (Add Item takes one, and Edit can add
one to an existing row) coverage would move from about 19% to about 83%. The feature is a modest display today and grows with
every amount entered; cross-day demand, the next gap, is now tracked too ([KNOWN_ISSUES.md](KNOWN_ISSUES.md) #10), and binds on exactly the lines this section says can be checked.

### Where quantity tracking reaches

MealSight compares recipe amounts against pantry quantities wherever the units allow it, and reports the rest as
unchecked rather than estimating.

In practice that means roughly one or two ingredient lines per recipe. Most pantry rows are held the way people actually
store food ("1 jar", "1 head", "1 bag"), and nothing in those units can be compared to "200 g" or "2 cups". The same
boundary explains three behaviours that otherwise look like gaps: the sufficiency display ("have 1 of 3") covers only the
lines it can measure, cooking deducts only those lines, and cross-day depletion in the meal planner binds on only a few
ingredients per plan.

Closing it would mean unit conversion: density tables, assumed package sizes, count-to-weight estimates. We decided against
it. Those are all estimates, they stack, and the failure mode is silent. Telling someone they have 0.7 of the chicken they
need when they have plenty is worse than telling them it could not be checked.

Measured effect: adding cross-day depletion tracking, which fixed a real bug where plans could be genuinely infeasible,
changed the demo plan's cookable count from 4 of 7 to 4 of 7. On that pantry the checkable lines in a 7-day plan are a
handful (lime, tomatoes, olive oil, cumin, flour), so the tracking is correct and rarely visible until someone enters amounts.

### Where nutrition reaches

Nutrition is computable for 126 of the 250 recipes; for the other 124 the corpus gives a count (4 eggs, 2 large carrots)
rather than a weight for too much of the dish, and no weight is invented, so no figure is shown and the reason names the
ingredients that could not be measured. That is a stated boundary, not a defect: it is the quantity boundary above applied
to calories. A line is weighed only when its unit says how much it is (grams, cups, tablespoons, and the four countable units
with one accepted size: a clove of garlic, a 400 g can, a pinch, a dash). A bare count is left out, and so are the units whose
weight depends on what is being counted: `stick` was once 113 g (a US butter stick) and in this corpus is only ever celery or
rosemary, and `slice`, `piece`, `bunch`, `packet` and `handful` are the same kind of guess. A weight written in the recipe
("2 (460g) Chicken Legs") is read, because it is stated and not estimated.

Three rules follow, each chosen so that a number is never more confident than its data:

- **A figure needs at least half the ingredients counted and no critical ingredient left out.** Otherwise it is withheld. Rosol,
  a chicken soup, summed to 6 kcal with its chicken left out; a caveat under that number does not stop anyone reading it.
- **A figure from only some of the ingredients is a floor, and reads "at least".** In the panel, the plan, the weekly grade, the
  text answer, the reasoning facts and the model's prompt (which is also told not to call the dish light). Only a recipe with
  every ingredient counted (7 of 250) reads as a plain figure. The `low_carb` and `low_calorie` tags need every ingredient
  counted too, because a floor can show "at least" and never "at most".
- **Coverage is measured by ingredient line, not by mass.** A figure that passes the floor can still understate badly when a
  dropped line was a large part of the dish. Grilled Mac and Cheese Sandwich shows "at least 472 kcal" at 79% coverage, with
  its bread and both cheeses unmeasured: 11 of 14 lines counted, and the missing three are most of what a sandwich is. The
  figure is true as a lower bound and says so, and is still far from the dish's real total. A mass-weighted floor would need
  the weights we decided not to estimate.

## What the system refuses to claim

- **Nutritional restrictions are disclosed, not enforced:** low-carb, keto, low-sodium, low-fat and paleo. Measured over the
  whole corpus the estimates cannot support a filter (a baked-potato dish at 13 g of carbohydrate per serving, a tomato
  soup at 241 g; sodium from 6 to 33,192 mg). A filter built on that would look authoritative and be wrong, so the
  response states "NOT ENFORCED" instead. This is the correct call: a visible gap is safer than a confident error.
- **Halal and kosher are partial.** Pork and alcohol (halal) and pork, shellfish and meat-with-dairy (kosher) are excluded by
  ingredient. Slaughter and certification cannot be checked from a recipe's ingredient list, and the answer says so.
- **Allergen and ingredient-based diets are enforced**, against each candidate's ingredient list, because that data exists.
  The rule is simple: enforce what can be checked, state what cannot.

## Evaluation limitations

These are choices about how the suite was built. Full detail is in [EVALUATION.md](EVALUATION.md) section 6.

- **The pantry fixture is one pantry** (73 of 250 recipes cookable; all the recorded scores were measured on it); about twenty of Dimension 2's thirty original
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
  of the days that are complete, labelled. Real corpus (2026-12-27): 7 of 250 recipes have full coverage, 119 more have a figure that is a
  lower bound, and 124 have no figure; a day with no figure counts as no data, so a week with several of them has no weekly figure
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
- **Purchase tracking is a boolean.** A line is bought or it is not, so "bought 2, now need 4" cannot be represented. The line is
  marked when the quantity grows instead.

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
