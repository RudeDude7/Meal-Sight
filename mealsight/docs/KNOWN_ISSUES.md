# Known Issues

Deferred findings from prior verification passes. Each entry below was deliberately not fixed
at the time it was found — recorded here instead of silently left implicit, so the reason it
was deferred and what a real fix would involve isn't lost.

## 1. `derive_dietary_tags`'s `EGG_TERMS` check uses raw substring matching (superseded 2026-12-26)

> **Superseded.** The blocklists this entry describes were deleted. Tags are now derived by
> `mealsight.matching.diet.derive_dietary_tags` from the same whole-word rules that enforce the restriction, so the
> substring problem and the drift between two lists no longer exist. The entry is kept for the history.

**Where:** `backend/mealsight/seed/recipe_parsing.py`, `_any_term_matches` / `EGG_TERMS`.

**Description:** Dietary tag derivation checks whether any ingredient name contains an
`EGG_TERMS` entry (`egg`, `eggs`, `egg yolk`, `egg white`, `mayonnaise`, `meringue`) using plain
substring containment (`term in name`), not whole-word matching. `"egg"` is a substring of
`"eggplant"`, so a recipe whose only "egg-like" ingredient is eggplant would incorrectly have
its `vegan`/`egg_free`-adjacent classification affected as if it contained real eggs.

**Currently masked because:** the seeded recipe corpus (sourced from TheMealDB, which leans
British/international) consistently uses "aubergine" rather than "eggplant" for this vegetable,
so the collision has not yet produced a wrong tag on any real recipe in the current 250-recipe
corpus. It is a live bug, just not yet triggered by the data on hand.

**Why deferred:** found during the Phase 2.2 importance-heuristic investigation, which was
explicitly scoped to `assign_importances`, not `derive_dietary_tags`. The same substring-vs-
whole-word bug pattern was fixed in `assign_importances` in that session (see
`_matches_any_term_whole_word` and its docstring, which documents the near-identical
`"reggiano"` contains `"egg"` bug it replaced) — fixing `derive_dietary_tags` too would have
been a reasonable, low-risk extension of that same fix, but doing it unprompted, outside the
task's stated scope, was judged more likely to cause confusion than help, especially since it
would trigger a re-seed and a fresh dietary-tag audit of the whole corpus.

**What a fix would involve:** replace the substring check in `_any_term_matches` (used by
`derive_dietary_tags` for `MEAT_TERMS`, `DAIRY_TERMS`, `EGG_TERMS`, `HONEY_TERMS`, and
`NUT_TERMS` alike) with the same `\b`-word-boundary regex approach already used in
`_matches_any_term_whole_word` for importance assignment. This should be done for all five term
lists at once, not just `EGG_TERMS`, since the same collision risk exists wherever any of those
lists' entries could be a substring of an unrelated ingredient name (worth a fresh scan for
other collisions, not just eggplant/egg, before shipping). It requires a full re-run of
`mealsight-seed` afterward and a fresh dietary-tag safety audit (the same kind of check
`scripts/audit_recipe_data.py` already runs) to confirm nothing regressed.

## 2. Non-protein defining ingredients never reach `critical` importance

**Where:** `backend/mealsight/seed/recipe_parsing.py`, `assign_importances`.

**Description:** An ingredient can only become `critical` two ways: its normalized name is a
literal substring of the recipe's own title, or (if nothing matches the title) it's the first
ingredient matching a `PROTEIN_TERMS` entry. Ingredients that define a dish without being a
protein and without appearing in the recipe's title text never become `critical` — they default
to `important`, indistinguishable from any other supporting ingredient in the recipe. Example:
potato is the defining ingredient of a Spanish tortilla (tortilla española = potato omelette),
but "potato" appears nowhere in the English title "Spanish Tortilla," and potato isn't a
`PROTEIN_TERMS` entry — so it's classified `important`, not `critical`, and a matcher run
missing only potato scores the same as if it were missing any other supporting vegetable.

**Why deferred:** found during the same Phase 2.2 importance-heuristic investigation, which
explicitly asked not to over-engineer a fix without a clear pattern. Fixing this well requires
a genuinely subjective judgment call — which non-protein ingredients are "defining" enough to
deserve `critical` (potato for a tortilla, arguably rice for a fried rice, pasta shape for a
pasta dish) is a fuzzier line than the mechanical substring-matching bug in issue #1 above, and
a poorly-scoped staple-ingredient list risks scope creep or overcorrecting toward marking too
many things critical. Two other sampled recipes in the same review (Fettucine alfredo, Baingan
Bharta) hit the same gap from the opposite direction — no ingredient matched either rule at all,
so no ingredient became critical for those recipes, rather than the wrong one being picked.

**What a fix would involve:** a real design decision, not a mechanical patch — likely a curated
list of non-protein "defining staple" terms (starches central to a dish's identity: potato,
rice, pasta shape names, bread) analogous to `PROTEIN_TERMS`, checked as a second fallback tier
after the title-match and protein-match checks both fail. That list would need its own
deliberate scoping (which staples count, and for which dishes) and its own test coverage before
being trusted — exactly the kind of judgment call this task's "don't over-engineer" instruction
was aimed at avoiding without first confirming the error rate justifies it.

## 3. WebSocket subscriptions are not origin-checked

**Where:** `backend/mealsight/api/routers/ws.py` (`/ws/{session_id}`) and the CORS setup in `backend/mealsight/api/app.py`.

**Description:** `CORS_ALLOWED_ORIGINS` is enforced by Starlette's `CORSMiddleware`, which only applies to HTTP
requests. Browsers do not apply CORS to WebSocket upgrades at all, and the backend does not look at the `Origin`
header of the upgrade request. So the allow-list protects the REST endpoints but not the WebSocket: a page served from
any origin can open `/ws/{session_id}` and subscribe, provided it knows the session id. (Verified against the
deployed file set: a cross-origin upgrade with an allowed `Origin` succeeds, and nothing in the code would reject a
disallowed one.)

**Why it is not exploitable in practice:** a session id is a random UUID (version 4, from `uuid.uuid4()`), returned only
to the client that started the run, so it cannot be guessed or enumerated, and a session only carries that one run's
progress messages and result. There is also no authentication or per-user data in this single-user demo for the
socket to expose beyond that. It is an inconsistency in the protection, not a known leak.

**Why deferred:** low risk for a single-user demo, and the check is easy to get subtly wrong: an exact-match allow-list
would reject non-browser clients that send no `Origin` and any preview deployment not on the list.

**What a fix would involve:** read `websocket.headers.get("origin")` in the WebSocket handler before `accept()` and close
with code 1008 (policy violation) when it is present and not in `settings.cors_allowed_origins`, reusing the same list
so REST and WebSocket cannot drift apart. Decide explicitly what to do with a missing `Origin` (non-browser clients,
tests) and add tests for an allowed origin, a disallowed origin and an absent one. If sessions ever carry user data,
also bind the session id to the requesting client (for example a short-lived token returned by `POST /api/recommend`
and required on the upgrade), since the Origin header is not a credential.

## 4. "Water" is a required ingredient line in 36 recipes (resolved by #11)

**Where:** `backend/mealsight/seed/recipe_parsing.py` (`assign_importances`) and the recipe corpus.

**Description:** TheMealDB lists "Water" as an ingredient, and the seeder gives it the default `important` importance like
any other line. A pantry has no row for tap water, so every one of those recipes reports water as a missing required
line. The new gap rule counts it, so it can tip a recipe that is otherwise cookable over its allowance.

**Why deferred:** found while enriching the demo pantry. Adding a "water" pantry row would make the number look better
without fixing the cause, and a "free ingredients" list (water, ice) is a small design decision about what the matcher
should treat as always available.

**What a fix would involve:** either mark water `optional` at seeding (and re-derive the Dimension 3 cases that
mention it), or a short always-available list in the matcher, applied before the missing-line count.

## 5. Some recipes carry wrong dietary tags and implausible cook times (tags resolved 2026-12-26; cook times open)

> **Tags: resolved 2026-12-26.** 36 recipes lost 45 tags that their ingredients contradicted (fish, oxtail, suet,
> gelatin and anchovy tagged vegetarian or vegan; pastry, biscuits and pasta tagged gluten-free; feta and creme fraiche
> tagged dairy-free; hazelnuts spelt "Hazlenuts" tagged nut-free; `gluten_free` on Lasagne). **Root cause: two definitions.**
> The tag generator had its own blocklist, separate from the lexicon that enforces the restriction, so a term could be
> enforced and still not tagged, and the two drifted. The seeder's own blocklist was deleted and tags now
> come from the enforcement lexicon in `mealsight/matching/diet.py`: one definition. `tests/test_seed/test_corpus_tags.py` fails if any
> tag contradicts its ingredients, and Dimension 2 now checks ingredients, not tags. The cook-time half of this entry
> is still open.

**Where:** `backend/mealsight/seed/recipe_parsing.py` (`derive_dietary_tags`, `estimate_cook_time_minutes`) and the corpus.

**Description:** Found while re-deriving the Dimension 2 labels. "Escovitch Fish" (red snapper) is tagged `vegetarian` and
`vegan` because its meat-term list has no word for that fish. Cook time is estimated from the instruction text, and some
estimates are far too short: Big Mac 2 minutes, General Tsos Chicken 4, Escovitch Fish 8. The scorer trusts the stored
tags and times, so such a recipe can satisfy a request (vegan, or 15 minutes) that it does not really meet.

**Why deferred:** reporting only; fixing it changes the corpus again (a new hash, a new Dimension 3 baseline) and the
tag list needs the same whole-word audit as KNOWN_ISSUES #1.

**What a fix would involve:** audit `MEAT_TERMS` against the corpus for fish and shellfish names, and replace the
heuristic cook-time estimate with a floor or a source value; then re-seed, re-derive the labels that rely on these
recipes (d2_12, d2_39, d2_54) and refresh the baseline.


## 6. The meal planner ignored per-recipe ratings (resolved 2026-12-14)

**Description:** Per-recipe ratings shaped a single recommendation but not a plan, so a 1-star recipe could appear in a
generated plan. The planner now reads `recipe_ratings` from the profile it already fetches and applies the same
`match_rank.recipe_rating_adjustment` as a recommendation (one function, so the two cannot disagree). A liked dish is also
exempt from the cross-plan variety penalty, so the lift and that penalty never fight.

**Still open:** the planner reads the server profile for ratings, restrictions and dislikes; the browser-local profile
reaches it only as request fields (restrictions, dislikes, servings). A rating given on another browser is not seen.

## 7. A renamed vision name comes back on the next scan (partly resolved 2026-12-12)

**What is fixed:** renaming a row whose name vision hedged ("meat look like ham or pork") now stores a per-installation alias
in `pantry.db` (`pantry_aliases`). The next photo that reads the same thing is corrected when the photo is read, on both
the Home path and the Pantry capture screen (which says "Corrected from ..."). Aliases are listed on the Pantry page with a
Forget button, renaming back to what vision wrote removes one, and a second rename replaces the first (history is kept in
`pantry_alias_history`). Nothing is written to `recipes.db`.

**What is still true:** an alias matches a reading by its content words in any order, with hedging and packaging words
ignored. Vision re-words hedged answers between runs of the SAME photo, so a correction only applies when it repeats. In
one live check on one photo (four hedged items renamed, then two more scans) 2 of 4 corrections applied on the first
re-scan and 1 of 4 on the second. Only hedged readings with something specific in them can be corrected: a name vision
said nothing about ("meat unspecified type") is numbered ("unidentified meat 1", "unidentified meat 2") but never aliased,
and a confident name that is simply wrong ("tomato" that was a red pepper) is not remembered, because that one correction
would then rewrite every future tomato.

**What a fix would involve:** ask the vision model for a closed set of names, or compare a hedged reading with the
user's earlier corrections by meaning (a sentence-embedding match) rather than by words.

## 8. Sealed and opened shelf lives share one default (16 reference rows)

**Description:** Found while auditing the shelf-life table for produce (2026-12-12). 39 reference rows have both a
refrigerated and a pantry figure, and `resolve_shelf_life` always takes the refrigerated one first. For 16 of them the
two figures describe different things, not different shelves: the pantry figure is for an unsealed can or jar and the
refrigerated one for the same food once opened. Examples: baked beans (5 refrigerated, 730 pantry), coconut milk (5 and
730), passata (5 and 365), tomato puree (10 and 730), curry pastes (30 and 365). A sealed can of baked beans is therefore
given 5 days and shown as expired within a week of being added.

**Why deferred:** the fix is a modelling decision, not a data tweak. The system does not know whether something is open,
and a printed date (the new expiry model) is the right answer for packaged food: it is exactly what a user should enter
for a can. Choosing "sealed" as the default would instead hide real spoilage for opened items.

**What a fix would involve:** either ask once ("sealed or opened?") for items in these categories and store it, or default
canned and jarred items to the pantry figure and show the opened figure only after the user says it was opened. Until
then the practical answer is to set the date from the pack on any canned or jarred item.

## 9. The Home photo path still double-counts a re-scanned fridge

**Description:** A photo on the Home page is merged by `update_pantry`, which adds quantities. Photographing the same
fridge twice therefore adds everything twice, and nothing tells the user it happened beyond the new "added N items" line.
The grocery capture flow on the Pantry page avoids this (it shows what is already stocked, asks add or replace, and spends
a single-use ticket); the Home path was deliberately left alone, because speed matters there.

**Why deferred:** a sighting and a purchase are different statements, and the Home path cannot tell which one a photo is.
Setting the quantity instead of adding would be wrong for a purchase and right for an inventory check.

**What a fix would involve:** treat a Home photo as an observation (set or reconcile quantities), keep "add" for confirmed
purchases, and let the user say which a photo is. Until then, use the Pantry page when adding stock.

## 10. Quantity sufficiency is per recipe, so a plan can promise the same eggs to three days (resolved 2026-12-21)

**Description:** The sufficiency display (`mealsight/pantry/sufficiency.py`, added 2026-12-14) checks ONE recipe against the
pantry as it is now: "Eggs: have 2 of 5". A meal plan that uses eggs on Monday, Tuesday and Wednesday checks each day
against the same dozen, so each day shows enough while the three together may not be. The planner's post-cook re-check
(`affectedDays`) catches the case where a cook uses an ingredient UP (the row disappears), not one that merely runs low, and
matching itself is by name, so a day can still read "can cook" with one egg left for a recipe that wants three.

**Resolved:** `mealsight/pantry/depletion.py` keeps a running pantry through the plan in day order, using the sufficiency
check's own arithmetic, and marks a day not cookable when what the earlier days left is below its need ("Eggs runs out on Wed:
it needs 2 and 0 are left after Tue"). Two balances are kept: one where only cookable days draw (the "cookable now" figure) and
one where every day draws (the shopping list and the "all N if you buy X" claim), because a day waiting on a purchase still
takes its share once cooked. It is a gate on `can_cook` for plan days only, never on the score or the schedule. Still true: it
binds only on lines whose units can be compared, but what can be compared widened on 2026-12-28: a row with a container
amount is measured in g or ml, and a recipe line is converted into that through stated weights, densities and sourced portions
(see "Where quantity tracking reaches" in SCOPE_AND_TRADEOFFS.md, which records the reversal). Since the same day what one cook
takes is `amount_to_deduct`, so an indivisible item (egg, can, tin, packet, stock cube) counts as a whole one per cook.

**Measured effect** (the demo plan, 7 days, measured 2026-12-21 with no container amounts entered; not re-measured since): 4 of 7
days cookable before depletion tracking and 4 of 7 after. The fix corrects a plan that could promise the same ingredient to
several days; on that pantry few lines could be checked (a handful: lime, tomatoes, olive oil, cumin, flour), so the count
did not move.

*Original reasoning, kept:*

**Why deferred:** the fix changes how a plan is scored, not how a day is shown. It needs a running pantry through the
schedule and a decision about what the scheduler does with a shortfall; the sufficiency signal was deliberately built as a
non-blocking display, and a plan that silently dropped or reordered days on it would be the surprise the plan avoids.

**What a fix would involve:** carry a mutable copy of the pantry's quantities through `build_schedule` in day order, subtract
each planned day's scaled need (the same `scaled_quantity` and countable rounding the cook uses), and mark a day short when
what remains after the EARLIER days is below its need ("have 2 of 3 after Monday and Tuesday"). Show it with the existing
`SufficiencyNote`; optionally add a small scoring penalty so the scheduler prefers a spread of ingredients, but not a gate.
It is only as good as the quantities it can check, which is the point of [SCOPE_AND_TRADEOFFS.md](SCOPE_AND_TRADEOFFS.md)
("Quantity: what 'enough' can and cannot say").

## 11. The matcher modelled water as a shoppable ingredient (resolved 2026-12-21)

**Where:** `backend/mealsight/matching/matcher.py`, `backend/mealsight/matching/assumed_available.py`, the recipe corpus.

**Resolved:** `match_recipe` now treats an assumed-available line as matched, so water and ice count as on hand for the
score, for `can_cook` and for the size-scaled gap rule. One definition, `is_assumed_available()`, serves both the matcher and
the presentation tag (`assumed_available` on a grocery line, a scaled recipe line and a "what to buy" step), so the two cannot
drift. The recipe still lists water in its own ingredient list (the soup does need water); only the shopping is hidden. The set
is water, tap and boiling water, ice, ice water and ice cube. Anything bought as a product is excluded: sparkling, mineral,
spring, soda and bottled water, rose water and coconut water. The normaliser folds "bottled water" into "water", so that name is
guarded explicitly before normalising.

**Measured effect** (the 80-row live pantry, 250 recipes): cookable 6 to 13, score sum 51.4654 to 54.4103, per-recipe hash
`eea1b6f80cf623d2` to `48b7cc676e439ad8`. Seven recipes became cookable and none stopped being: Chocolate Avocado Mousse,
Jamaican Beef Patties, Red Peas Soup, Chicken Congee, Corba, Pizza Express Margherita, Feteer Meshaltet. 32 scores rose and none
fell. The what-if explorer and the minimal-unlock list no longer name water. **The recorded evaluation baselines are stale
until the next full run** (they were measured with water counted as missing); no threshold was changed.

*Original reasoning, kept:*

**Description:** Water is a required (`important`) line in 39 of 250 recipes (34 "Water", 2 "cold water", 1 "boiling water",
and others), and a pantry has no row for it, so the matcher reports it as missing. It lowers the match score and counts
toward the gap rule, so it can stop an otherwise cookable recipe being `can_cook`. This extends #4, which found the cause.

**First step taken (presentation only), then superseded:** a tag and one front-end helper hid water from the shopping list, the
copied list and the missing list. On its own that left a recipe reading "can't cook yet" with nothing visible to buy, because
the only thing short was water, so the matcher change above was made as well.

**Why it had been deferred:** treating water as available inside the matcher changes `can_cook`, the scores and the recorded
evaluation baselines, so it is a decision about the measurements, not about display.

## 12. The freshness bonus paid full credit for food that had already expired (resolved 2026-12-26)

**Where:** `backend/mealsight/agent/nodes/match_rank.py` (the freshness term) and the meal planner's scheduler, which reads the same flag.

**Description:** A recipe that used an expiring ingredient earned the full freshness bonus, and an ingredient already past its
date still counted as expiring. Food up to two days past its estimated shelf life stays usable for matching (see
SCOPE_AND_TRADEOFFS.md, "How expiry works"), so it kept being flagged and kept paying out. On the live pantry 28 recipes earned
the bonus for that reason alone.

**Resolved:** expired food now earns nothing. The credit also scales with how soon the food goes, and a recipe that uses more
expiring items earns more, up to the same ceiling as before. The planner's scheduler reads the same rule, so the two cannot
disagree. The evaluation's own freshness rule was rewritten from that intent and shares no code with the ranking.

## 13. Re-rolling a plan could leave a leftover day attached to a source day that had been re-rolled (resolved 2026-12-22)

**Description:** A leftover day eats from the day it was cooked on. Re-rolling re-rolled the source day of a leftover pairing
while the leftover day stayed attached, so the leftover day served a dish nobody had chosen.

**Resolved:** fixed when the leftover day became user-selectable. A leftover pairing is now held on re-roll, and the user removes
the leftover day first if they want the source re-rolled. (Leftover days are described in SCOPE_AND_TRADEOFFS.md, "Leftovers, and
what the weekly nutrition figure claims".)

## 14. Editing a confirmed plan silently rewrote the server-side grocery list (resolved 2026-12-22)

**Description:** An effect pushed the rebuilt shopping list to the server on every edit of a confirmed plan, with no banner and no
prompt, so a list the user had already started shopping from could change underneath them.

**Resolved:** the push is replaced by a pending-changes banner that needs explicit acceptance. It appears only when the list
would actually change, and it survives a reload, so a change is neither applied behind the user's back nor lost.

## 15. At dinner hours the recipe search drops dessert recipes, so an expiring ingredient can match nothing (open)

**Where:** `backend/mealsight/agent/nodes/search_recipes.py` (`MEAL_TYPE_TO_CORPUS_TYPES`, `MIN_MEAL_TYPE_POOL`) and the clock-to-meal-type
rule in `backend/mealsight/user_intelligence/context.py` (`_meal_type_from_hour`).

**Description:** At 17:00-20:59 the meal type is "dinner" and the search is limited to main and side recipes (179 of the 250).
An ingredient whose only recipes are desserts is still flagged as expiring, and then matches nothing. The user is told
"this recipe does not use it" and is not told that recipes using it were filtered out. The "too few results, searching every
meal type" relaxation never fires, because the dinner pool is 179 recipes against a threshold of `MAX_SEARCH_RESULTS`.

**Found by:** the evaluation. The Dimension 4 cases were authored for the afternoon-snack window, where desserts are included, and
their score moved with the hour the evaluation ran. The evaluation is now pinned to 16:00 (`backend/eval/clock.py`), so this
behaviour is **not measured**: freshness at dinner hours is untested.

**What a fix would involve:** say so when the filter hides a recipe that uses an expiring item, or relax the meal-type filter for
exactly those recipes, then add Dimension 4 cases authored for dinner and run them pinned to a dinner hour.

## 16. Dimension 5 reads corpus tags for the five tag-backed restrictions (open)

**Where:** `backend/eval/dimension5.py`, `in_aligned_set`.

**Description:** For vegetarian, vegan, dairy_free, gluten_free and nut_free the scorer decides whether a recipe is "aligned" from
the corpus tags. The system under test filters from the same lexicon the tags are derived from, so the check can agree with the
system because they share a source, not because both are right. It is the same tautology Dimension 2 had before it was changed to
check ingredients (see #5). Not yet fixed.

**What a fix would involve:** check ingredients with the scorer's own rules, as Dimension 2 now does, and re-run Dimension 5.

## 17. More than one `grocery_lists` row can hold status 'active' (resolved 2026-12-29)

**Description:** Reads take the most recent row with status 'active' (`ORDER BY id DESC LIMIT 1`). `create_grocery_list` inserted a new
active row without retiring the old one when no plan was active, so three recommendations left three active rows, and the older ones
stayed active until a plan was confirmed.

**Resolution:** `create_grocery_list` now retires the previous active row, and the schema enforces it: a partial unique index
(`one_active_grocery_list ON grocery_lists(status) WHERE status = 'active'`) makes a second active row impossible. A database that
already holds several is repaired when it starts (`db/init.py`: the newest stays active, the rest become 'replaced'), so the index can
be created. 'recommendation' rows are now pruned like 'replaced' ones (newest 10; `KEEP_RECOMMENDATION_LISTS`). The real database had
one active row and five recommendation rows: nothing was retired or deleted; it was backed up first
(`data/backups/pantry.pre_one_active_index_20261229.db`).

## 18. 142 ingredients appear as a unitless count in one recipe and by weight or volume in another (open)

**Description:** The same ingredient is written "2 onions" in one recipe and "200 g onion" in another, or "1 milk" and "250 ml
milk". A plan that combines them can produce "1 milk plus 250 ml". The sum is meaningful for onions (a count can stand for a
weight) and meaningless for milk (a count of what?). 142 ingredients have this shape.

**What a fix would involve:** a per-ingredient decision about whether a bare count means anything, which is the same
boundary as the unit-conversion question in SCOPE_AND_TRADEOFFS.md ("Where quantity tracking reaches"), so it is not a patch.
That boundary moved on 2026-12-28: the decision against conversion was reversed, and a bare count is now weighed where a
USDA portion gives a typical size (labelled "about"). The count of 142 was measured before that and before the parser fixes
of 2026-12-28, and it is not comparable to a re-count (a re-count on 2026-12-29 of ingredients with a bare count in one
recipe and a weight or volume in another, counting a line as a bare count when its unit is empty, "count", "piece" or
"whole", gave 72). The question that remains is for the ingredients with no sourced portion.

## 19. The grocery list migration runs on every startup (open)

**Description:** A one-off cleanup of the grocery list tables runs each time the backend starts. It is idempotent, so running it
again changes nothing, but it is a one-off living permanently in the boot path, which reads as though it were still needed.

**What a fix would involve:** record that it has run, or remove it once no deployment still holds the old shape.

## 20. `pantry.freshness_status` is named for something it is not (open; fold into the next migration)

**Description:** The column, the `PantryItem`/`PantryItemInput` fields and the tool and API payloads call it `freshness_status`, but
it holds the CONDITION a photo observed ("fresh", "wilted", ...), not anything date-based: it reads "fresh" for food that expired
weeks ago. Expiry is `days_remaining`. Its meaning is now documented on the column, the models and the tool docstrings, and the
`freshness_filter="fresh"` option no longer returns expired or expiring food (it means: more than `expiring_soon_days` left, and
observed fresh). The name still misleads.

**What a fix would involve:** rename the column to `vision_condition` (matching `vision_text` and `vision_confidence`) with
`ALTER TABLE ... RENAME COLUMN`, and update the models, the tool and API payloads, the eval and test-session inserts, about 15
test fixtures and the frontend types. Deliberately NOT done on its own: it is a migration on the user's real pantry for a name,
so it waits for a migration that is happening for another reason.

## 21. `eval/provenance.py` reads its lexicons through a dynamic import that nothing type-checks (open)

**Description:** `component_versions` fetches the modules it hashes with `_module("mealsight.matching.normalize")` (and seven more),
which returns `Any`, then reads their tables by name, nine of them private (`normalize._CONTAINER_WORDS`, `normalize._PREP_MODIFIERS`,
`cuisine._FAMILIES`, `cuisine._REGIONS`, `dietary._DIETARY_RESTRICTION_SYNONYMS`, `backstop._PATTERNS`, `_SELF_CORRECTION`, `_NEGATED`,
`_POSSESSION`). mypy and ruff cannot see any of them, so renaming or moving one of those tables breaks provenance with no static
warning. It happened on 2026-12-29: making the singulariser's two data tables public (finding 8) left `normalize._UNCOUNTABLE_EXCEPTIONS`
behind, and only two tests that happen to run `component_versions` caught it, as an `AttributeError` at run time. The failure is loud
when provenance runs, not a silently wrong hash, but it is first visible then, and provenance is what the final eval run records.

**What a fix would involve:** import the modules normally (`from mealsight.matching import normalize`) so mypy checks each attribute, and
expose the hashed tables under public names or through one `lexicons()` function per module that the provenance reads, so a rename is a
type error in the module that owns the table. Deliberately not changed now: it is eval plumbing whose output the baseline records, and
the change should be made and verified together with the eval run and corpus-hash re-record that are already owed.

## 22. Containers of different sizes are averaged into one size (open: shown honestly, proper fix deferred)

**Description:** A row stores ONE `package_amount` (the size of a container) and a `quantity` (how many). Adding a container of a different
size to a tracked row (a 500 g bag beside a 1 kg one) replaces the size with the average weighted by container count, and the count
becomes `ceil(remaining / average)`. `remaining_amount` stays exactly right (it is the true sum), but "3 bags of 833.33 g" would be false: no
such bag exists. Cooking is unaffected, because it draws from `remaining_amount`.

**What is done (2026-12-29):** a nullable `pantry.sizes_differ` column is set when a container of a different size is added. A flagged row
shows only what is left ("1.5 kg left"), with no size and no container count, in the pantry row and in the cook receipt. It clears when the
user states a size (the edit form, or Replace) or the row stops being tracked or is used up; cooking from it, editing what is left or adding
a bag of the average size do not clear it, because none of those say what the containers are. Rows built from mixed sizes BEFORE the column
existed read as "sizes do not differ" and cannot be told apart; the real pantry had none (every tracked row held one container).

**Removing by count takes an average share, not a container's worth.** Taking "1 of 3 jars" off a tracked row removes one third of what
is left (`remaining x removed / containers`), because a row that stores one average size cannot know what any one container really holds:
if the three jars were 500 g, 500 g and 100 g with 700 g left, the jar that was thrown out may have been the 100 g one, and the row cannot
say. It is the same limit `sizes_differ` exists for, and it is the honest choice for a row that keeps one size (taking a fixed size per
jar would leave the count and the amount disagreeing, which the container rule forbids). Taking every container deletes the row; taking
more than there are removes everything and records the discrepancy. A per-container size (below) is what would make this exact.

**What the proper fix involves:** a size per container (a child table or a list on the row), so the count, the size and "how many bags are
left" are all true. Deferred: a schema change for a case no demo reaches.

## 23. A confirmed plan exists only in the browser (open; for part 2 of the design session)

**Description:** The plan (its days, locks and the shopping list worked out from it) is held in the browser's local storage. The server
keeps only the Grocery list that was made from it. Three consequences:

1. The expectation "delete 2 tomatoes and the list updates to 4" cannot be met server-side: nothing on the server can re-work the plan when
   the pantry changes. Today the list updates when the user accepts an update (the plan page's button, the Grocery page's banner), and the
   Grocery page's banner now also compares the shared list with the plan as it works out now, so a stale list is flagged even when the
   browser's own copy of the plan has not changed.
2. Plans do not survive a device change or cleared browser data: the Grocery list remains, the plan behind it is gone.
3. The demo script cannot seed a plan cleanly: a plan has to be created and confirmed through the page (or by writing the browser's storage),
   it cannot be loaded from the backend's seed data.

**What a fix would involve:** store the confirmed plan on the server (one row, like the active list), and have the server re-evaluate it
when the pantry changes or on read. That also decides whether an out-of-date list should be flagged or rewritten (today: flagged, by
design).

**Two tabs of one browser (guarded since 2026-12-29, with limits).** The plan is held in each tab's page as well as in storage, so a tab
left open used to write its old picture over what another tab did (a cook logged in one tab read as "planned" again in the other). A tab
now remembers what it last read or wrote, refuses a write if the stored plan is no longer that, is told through the `storage` event when
another tab (or the Grocery page) changes it, and then shows a banner saying what showing the other tab's plan would discard. It never
adopts the other plan on its own. A write that would change nothing is not made, so opening a second tab is not an edit. The limits, which
are accepted and not chased here:
- localStorage has no compare-and-swap, so two tabs writing in the same instant can still interleave;
- nothing reaches another browser or device: that is this issue (#23) and needs a server-held plan;
- two tabs that both press Confirm still make two plan ids, and the Grocery list keeps whichever was sent last.

## 24. A partial purchase takes the whole line off the list, then it reappears at the next sync with the remainder (scheduled)

**Description:** Stocking a line buys it: the line leaves the grocery list and `plan.stocked` records it, whatever the amount. Buy 100 g
against a 500 g line and the line vanishes; at the next sync it returns saying 400 g (since 29 Dec 2026, `plan_answers` compares what the
pantry holds with what the plan needs). That is correct but confusing: the user sees the line disappear and come back.

**What a fix involves:** `stock_grocery_items` should compare the amount bought with the line's need when it is comparable (the same
measuring as `plan_answers.shortfall`) and, when a real shortfall remains, keep the line on the list with the remainder instead of
removing it and recording `stocked`; only a line that is fully covered, or one that cannot be compared, leaves as it does now.

**Status:** deliberately NOT done with the `plan_answers` change. It changes `stock_grocery_items`, so it goes after that lands and is
proven in use, not alongside it. Scheduled, not a closed question.

## 25. Recommendation grocery lines carry no amounts (open)

**Description:** `agent/grocery_feed.py` builds the lines a recommendation hands to the grocery list with `quantity: None` and
`unit: None`, so a recommendation's list shows only names ("basil", "thyme"), not "2 tbsp". A plan's list does carry amounts.
Two things follow: the user is not told how much to buy, and the answers model (bought lines compared with what the pantry holds)
has nothing to compare, so on these lists a bought line falls back to "stays answered while the pantry still holds it".

**What a fix would involve:** carry the recipe's scaled quantity and unit through `grocery_ingredients` (the plan path already
does it from the same recipe data), and decide how a recipe line the pantry only partly covers is stated.

## 26. The evaluation baseline and its provenance hashes are stale; the matcher gate is red (open)

**Description:** The baseline was recorded from one scorecard on 2026-12-26 (`run_1798341095`). Since then the recipe corpus,
the extraction prompt and the dietary lexicon changed, and a region layer was added, so five provenance values differ
(`recipe_corpus`, `extraction_prompt`, `diet_groups`, `avoid_groups`, and the new `cuisine_regions`; table in
`backend/eval/README.md`). `eval.compare --strict-data` fails on the corpus hash, so the matcher-gate job in `ci.yml` is red as of
HEAD (reproduced locally; the real CI runs were not visible). No full evaluation has been recorded since 2026-12-26.

**What a fix involves:** one full scorecard from a clean tree with the clock pinned, scores and hashes recorded together
(`python -m eval.compare <scorecard> --update --reason ...`); about 1 h 46 min and 467,000 tokens at the current rate limit.
Deliberately not done by editing the hashes.

## 27. The Grocery banner does not see a plan answer lapse on its own (open)

**Description:** The Grocery page flags a stale list when the plan, worked out against the pantry now, differs from the browser's
copy (which includes any growth in a declined line's need), or when the shared list is out of step with the plan's lines. It does
not itself apply the rule that decides whether a bought line or a dismissal still answers the need, because that needs the
plan's quantities and the pantry, which the page does not hold. A declined line whose need grew, with nothing else changed in
the plan, would not raise the banner; in practice a plan's growth changes its list, which does. Records written before
the answers model stored a need (the real active plan's `stocked: ["yeast"]` is one) never lapse on quantity.

**What a fix would involve:** have the server answer "would a sync change this list" for a given set of sections, and show the
banner from that.

## 28. Small grocery-list edges (open, low)

- Removing a name that is not on the list reports success and does nothing.
- Stock a line, add it back by hand, remove it by hand, then sync while the pantry holds it: the line comes back, because the
  hand-added line was the user's own and its removal records nothing for the plan.
- Stocking a line only partly takes it off the list until the next sync (tracked as #24).
- Undoing a removal (`restore_grocery_items`) can bring back a line whose name is in `plan.stocked`; it should skip those.

## 29. The container rule was defined once and enforced nowhere (resolved 2026-12-29)

**Description:** A pantry row's amount columns obey one rule: untracked, `quantity` is above 0 or NULL (unknown); tracked, `package_amount`,
`package_unit` (g or ml) and `remaining_amount` are all set and `quantity = ceil(remaining / size)`. Only the application knew it, and three
write paths broke it (a count-only removal on a tracked row, blank plus blank becoming 0, a fractional container count given with a size),
while the scripts that seed the pantry wrote SQL directly.

**Resolution:** `pantry/amounts.py::settle_amounts` is the one definition and every write path (capture, edit, remove, waste, update, the demo
loader, the test-session and plan-demo scripts, the evaluation seeder) settles its result through it. The database now enforces the same
rule: triggers in `db/schema/pantry.sql` refuse a violating INSERT or UPDATE on `pantry` (all-or-none package columns, g or ml, positive
amounts, `sizes_differ` 0/1/NULL, `quantity` above 0, `quantity = ceil(remaining / size)`, `remaining <= quantity x size`), a unique index
`pantry_name_unique` makes a second row for one name impossible (`update_pantry` runs an insert that loses that race again as a merge), and
triggers keep `grocery_lists.status` to `active`, `replaced` or `recommendation`. They were added to the real `pantry.db` after a backup
(`data/backups/pantry.pre_rules_20261229_193105.db`); every row of every table was identical afterwards.

**Limits:** SQLite cannot add a CHECK to an existing table, so these are triggers: they look at the row being written, never at rows already
stored, and a hand-written script that drops them can still bypass them. If a database ever holds one name twice, startup logs it and leaves
the unique index out rather than guessing which row survives. The plan JSON inside `grocery_lists` (`stocked`, `dismissed`, answers) and the
references between the three databases are still conventions, not constraints.

## 30. The match key damaged what was typed (resolved 2026-12-30)

`normalize_ingredient` replaced every non-ASCII letter with a space ("Crème fraîche" became `cr me fra che`, "açaí" was refused), the singularizer
stripped the "s" from verbs ("looks" to `look`) and from words that only end in s (`chillies` to `chilly`, `cheeses` to `chees`, `cookies` to
`cooky`: the plural no longer agreed with the singular), stripping a container word left its preposition behind ("strawberries in container" became
`strawberry in`), and an apostrophe or ampersand split a word (`hellmann s`). `fold_accents` now folds accents (NFKD, combining marks dropped, ß æ œ ø ł đ
mapped) before lowercasing, a vulgar fraction in a name is dropped as the quantity it is (it was briefly `1 2`), and the other three are fixed. The fold
table, the not-a-plural list, the dangling-word list and the key pattern are hashed into `component_versions`, which is why this went unnoticed before:
the hash covered the word lists but not the rule. `pantry/name_repair.py` recomputes a key from `display_name` at pantry-server start (a safety net:
a recomputed key another row holds is reported, never merged). The one damaged row in the live pantry (`strawberry in`, a duplicate sighting of
`strawberry` in another unit, so the app's own rename refuses to merge them) was removed after a backup (`data/backups/pantry.pre_strawberry_repair_20261230.db`);
`consumption_log` and `waste_log` still carry that name for the events that happened.
**Measured:** across all 250 recipes, one match score moves (Lamb Rogan josh 0.0571 to 0.1286: "Tomato Purée" now matches `tomato puree`) and no `can_cook` changes
(73 both ways). The Gruyère recipes already matched, because recipe and synonym row were mangled identically. The evaluation pantry is now 89 rows, not 90
(`strawberry in` and `strawberry` were always one item); recorded as a second equivalent in the baseline.

## 31. Preparation words were stripped from every name, including the ones that change the food (resolved 2026-12-31)

`_PREP_MODIFIERS` removes a word from a name before it becomes a match key. For most words that is the point; for some it made a different ingredient (`frozen yogurt` was `yogurt`, `Dried Apricots` were `apricot`), and a few real "same food" modifiers were not stripped (`Unsalted Butter` was not `butter`, so an expiring butter was not seen as used by a recipe that lists unsalted butter).
**The test for each word:** could someone holding the plain item cook the recipe? Butter for "unsalted butter": yes. Apricots for "dried apricots": no.

| Word | Verdict | Why |
|---|---|---|
| salted, unsalted | stripped (new) | the same recipe is cooked; nutrition keeps them (`nutrition_key`: unsalted butter 11 mg sodium, salted 643) |
| skimmed, semi-skimmed, full-fat, low-fat, reduced-fat, fat-free | stripped (new) | same: milk for semi-skimmed milk; nutrition keeps them (46 kcal against 61) |
| free-range, extra virgin, organic | stripped (new) | how it was produced, not what it is |
| charlotte, floury, waxy, maris piper, russet, yukon | stripped (new) | a potato is a potato to cook with |
| whole (milk), plain (flour, yogurt), frozen (peas), dried (oregano, thyme), ground (cumin), minced/ground (beef) | stay stripped | a plain holder can cook it |
| frozen yogurt, dried apricot / fruit / cranberry / fig / mango / tomato / mushroom, sun-dried tomato, ground almond / hazelnut / walnut / pecan / ginger, plain chocolate, whole wheat, hot chocolate / pepper, salted cod | kept (protected terms) | a different ingredient |
| smoked, cured | not stripped; the evaluation treats them as different | smoked salmon is ready to eat, not salmon to cook (**unsure**: could go either way) |
| ground beef, minced beef | stripped (**unsure**) | in this corpus "beef" stands for mince; a pantry "beef" is taken to cook it |
| raw, cooked | stripped (**unsure**) | "raw king prawns" and cooked prawns are not interchangeable, but one corpus line shows it |
| dried chilli | stripped (**unsure**) | fresh and dried chillies differ in heat and use |

Also: a recipe that uses a LESS specific pantry item ("chicken" for "chicken thighs") is cooked with it, so it now counts as using an expiring item (`expiring_uses(..., partial_items=...)`); `ground ginger` is linked to `ginger` (`GENERIC_PARENT`) because 11 of the corpus's 24 ginger lines are in teaspoons, so a spice jar cooks a generic "Ginger" line.
**Effect, measured on all 250 recipes (old code and corpus against new):** 10 match scores move, all up; one cookability flips, Salmon Eggs Eggs Benedict (not cookable to cookable; 77 cookable to 78). The corpus lost 3 duplicate butter lines the dedupe now catches (Apple Frangipan Tart, Salmon Eggs Eggs Benedict, Strawberry Rhubarb Pie), `recipes_snapshot.json` has a new digest, and the real `recipes.db` needs `seed_all --from-snapshot`. The eval pantry is 88 rows (`cream semi skimmed` merges into `heavy cream`, `ground ginger` is its own row). Real pantry: one key repaired (`ginger` typed as "ground ginger" to `ground ginger`), one collision left alone (`cream semi skimmed` against `heavy cream`).

## 32. Inline links are underline-only, in the same colour and weight as the text around them (open; a design-system decision)

Every inline link in the app (`<Link className="underline hover:text-ink-600">`) differs from its sentence only by an underline: same colour (`ink-900`), same weight, and the hover state is a slightly lighter ink. The "review them on the Pantry page" link after a photo rendered correctly and nobody saw it; the "Pantry page" link under the input panel is built the same way. The new "From your photo" card uses a bordered button for its link, which is one card fixed, not the question answered.
**Why it is not a bug fix:** what a link looks like is one decision for the whole app (colour, weight, an underline that is thicker or offset, or a pattern for "navigation that is the point of this sentence" versus "a reference inside prose"), and made once it changes every link at once. Made per card it produces a second inconsistency. About 20 inline links exist (`grep -rn "underline" frontend/src`).
**What deciding it involves:** pick the inline-link style in the design tokens, apply it in one component (`InlineLink`) that every `<Link>` in prose uses, and keep the bordered button for links that are the point of a block. Accessibility: the contrast of link against body text is currently 1:1, which fails the WCAG success criterion for use of colour unless the underline carries it.

## 33. A fresh data directory could not start the app, and the README path had never been walked (resolved 2026-12-31)

The grocery migration ran before the pantry tables existed (`no such table`), and the three MCP servers each creating the same new database files at once failed with `database is locked`; the lifespan now creates the three databases first, one after the other. Walking the README from an empty checkout also found: `.env.example` held bare names with no `=`, so the copy it tells you to make failed with "Missing required environment variable(s)" even for the offline seed; a failed `seed_all` or `reset_demo_pantry` printed its traceback and then hung (an open connection kept the process alive); the README said the demo pantry has 90 rows (89); and `reset_demo_pantry.py` refuses to run while ANY uvicorn or MealSight process is running anywhere on the machine, which the README did not say. All named in the README or fixed.

## 34. Two evaluation checks still read the system's own rules (open, low; logged 2026-12-31, not worth another run)

Found while removing the same shape of tautology from Dimension 5 (restrictions, protein) and `eval/analysis.py` (the normalizer and synonyms, now `eval/ownrules.py`):
- **Dimension 2, soft cuisine** (`eval/dimension2.py`, the soft-cuisine score) decides whether the recommended recipe's cuisine satisfies the requested one with `mealsight.matching.cuisine.cuisines_match`, the function the system filters with. A change to the cuisine families or regions would move the answer and the grade together. Narrow: it is one soft term, not a constraint.
- **Dimension 1, synonym map** (`eval/matching.py` via `dimension1.py`) uses the system's synonym table to decide that "scallion" equals "green onion" when scoring photo recognition. The ground-truth labels are hand-made; only the equivalences between names are shared. Lower risk: the table changes rarely and the benchmark was validated against it.
What fixing either involves: give the check its own short list of cuisine families (about 15 words) and its own equivalence pairs (about a dozen), as `eval/ownrules.py` does for foods.

## 35. Words inside parentheses stay in the match key (open; recorded 2026-10-16, re-checked 2026-12-31)

The normalizer deletes the brackets but keeps what was inside them, so a qualifier the model or the user put in brackets becomes part of the name. Run on 2026-12-31 (`normalize_ingredient`):

| Typed or returned | Match key |
|---|---|
| `onions (in a container on the bottom shelf)` | `onion in on the bottom shelf` |
| `sauce or jam (small orange jar)` | `sauce or jam orange` |
| `rice (uncooked)` | `rice uncooked` |
| `milk (2%)` | `milk 2` |
| `sugar packets (beaten sugar)` | `sugar sugar` |
| `packaged meat (looks like ham or pork)` | `meat looks like ham or pork` |
| `chicken (cooked)`, `tomatoes (canned)`, `butter (unsalted)` | `chicken`, `tomato`, `butter` (these words are on the preparation-word list, see item 31, so they vanish anyway) |

**Where it was found:** the 2026-10-16 vision re-measurement (`docs/VISION_FINDINGS.md`, section 4), which said "Not changed here; worth its own look" and which nothing tracked until now. It costs both vision models about 0.03 to 0.04 F1 after canonicalisation (production path: 0.535 to 0.504 for ministral-14b, 0.529 to 0.489 for ministral-8b; figures from October, not re-measured since), and an item stored as `onion in on the bottom shelf` will not match a recipe's `onion`.

**What it is not:** a scoring artefact. It is a real pipeline behaviour, and the user's own typed names can be hit in the same way (`milk (2%)`).

**Why it is open:** which bracketed words are a qualifier to drop (`in a container ...`, `small orange jar`, `looks like ...`) and which change the food (`uncooked`, `2%`, `unsalted`) is the same judgement item 31 made for preparation words, and it needs the same treatment: a decision per case, a test per decision, and a corpus rebuild if the key moves. It was not attempted while the full evaluation was running, because the matcher is part of the evaluation's provenance.

**What a fix involves:** drop a bracketed span whole when it contains a location, container or colour word or a hedge ("looks like", "probably"); keep it (without the brackets) when it is on the modifier list; add each example above as a test in `tests/test_matching/`.
