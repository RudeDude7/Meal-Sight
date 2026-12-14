# Known Issues

Deferred findings from prior verification passes. Each entry below was deliberately not fixed
at the time it was found — recorded here instead of silently left implicit, so the reason it
was deferred and what a real fix would involve isn't lost.

## 1. `derive_dietary_tags`'s `EGG_TERMS` check uses raw substring matching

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

## 4. "Water" is a required ingredient line in 36 recipes

**Where:** `backend/mealsight/seed/recipe_parsing.py` (`assign_importances`) and the recipe corpus.

**Description:** TheMealDB lists "Water" as an ingredient, and the seeder gives it the default `important` importance like
any other line. A pantry has no row for tap water, so every one of those recipes reports water as a missing required
line. The new gap rule counts it, so it can tip a recipe that is otherwise cookable over its allowance.

**Why deferred:** found while enriching the demo pantry. Adding a "water" pantry row would make the number look better
without fixing the cause, and a "free ingredients" list (water, ice) is a small design decision about what the matcher
should treat as always available.

**What a fix would involve:** either mark water `optional` at seeding (and re-derive the Dimension 3 cases that
mention it), or a short always-available list in the matcher, applied before the missing-line count.

## 5. Some recipes carry wrong dietary tags and implausible cook times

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


## 6. The meal planner ignores per-recipe ratings (and the browser profile)

**Description:** Per-recipe rating feedback (2026-12-12) is a term in `match_rank`'s ranking, so it shapes a single
recommendation. The meal planner (`agent/meal_planner.py`) builds its own composite from cuisine scores and does not read
`recipe_ratings`, so a recipe a user rated 1 star can still appear in a generated plan. It also reads only the server
profile, not the browser-local one (see the onboarding notes).

**Why deferred:** the planner scores five days against each other with its own variety rules; adding the rating term
there needs the same asymmetric treatment and its own tests, and no evaluation dimension covers the planner.

**What a fix would involve:** pass `recipe_ratings` into the planner's candidate scoring through
`match_rank.recipe_rating_adjustment` (one function, so the two cannot disagree), and test a plan that avoids a
1-star recipe while another cookable recipe exists.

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

## 10. Quantity sufficiency is per recipe, so a plan can promise the same eggs to three days

**Description:** The sufficiency display (`mealsight/pantry/sufficiency.py`, added 2026-12-14) checks ONE recipe against the
pantry as it is now: "Eggs: have 2 of 5". A meal plan that uses eggs on Monday, Tuesday and Wednesday checks each day
against the same dozen, so each day shows enough while the three together may not be. The planner's post-cook re-check
(`affectedDays`) catches the case where a cook uses an ingredient UP (the row disappears), not one that merely runs low, and
matching itself is by name, so a day can still read "can cook" with one egg left for a recipe that wants three.

**Why deferred:** the fix changes how a plan is scored, not how a day is shown. It needs a running pantry through the
schedule and a decision about what the scheduler does with a shortfall; the sufficiency signal was deliberately built as a
non-blocking display, and a plan that silently dropped or reordered days on it would be the surprise the plan avoids.

**What a fix would involve:** carry a mutable copy of the pantry's quantities through `build_schedule` in day order, subtract
each planned day's scaled need (the same `scaled_quantity` and countable rounding the cook uses), and mark a day short when
what remains after the EARLIER days is below its need ("have 2 of 3 after Monday and Tuesday"). Show it with the existing
`SufficiencyNote`; optionally add a small scoring penalty so the scheduler prefers a spread of ingredients, but not a gate.
It is only as good as the quantities it can check, which is the point of [SCOPE_AND_TRADEOFFS.md](SCOPE_AND_TRADEOFFS.md)
("Quantity: what 'enough' can and cannot say").

