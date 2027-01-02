# MealSight

[![CI](https://github.com/RudeDude7/Meal-Sight/actions/workflows/ci.yml/badge.svg)](https://github.com/RudeDude7/Meal-Sight/actions/workflows/ci.yml)
[![Eval regression gate](https://github.com/RudeDude7/Meal-Sight/actions/workflows/eval-full.yml/badge.svg)](https://github.com/RudeDude7/Meal-Sight/actions/workflows/eval-full.yml)

**Live demo: https://meal-sight.vercel.app/**

> The backend runs on Render's free tier and sleeps when idle, so the first visit after a quiet spell can take a minute or more to wake up. The page says so while it waits.

A meal recommender: send a photo of your fridge, a voice memo or text, and it suggests something you can cook with what you have. It is a single-user portfolio project built on free-tier APIs, with a five-dimension evaluation suite.

Built with AI assistance (an AI coding assistant) under the author's architecture and verification; [docs/WHAT_WENT_WRONG.md](mealsight/docs/WHAT_WENT_WRONG.md) records where that went wrong and what changed.

> **Status:** four of the five evaluation dimensions pass. Dimension 1 (ingredient recognition from photos) fails at 0.548 against its 0.60 threshold, so the suite reports **FAIL overall**. The benchmarked vision model was retired by the provider mid-project and the medium tier became unavailable on the free plan. The threshold was kept, not lowered to match. See [Evaluation](#evaluation).

![MealSight running a photo recommendation: pipeline steps and the live feed, ending in the recommended recipe](mealsight/docs/media/demo-recommendation.gif)

*A real run of the UI against a local backend (photo of a fridge plus "What can I cook for dinner tonight? Something light."). The run took 61 s because the free tier allows one model request every 30 s (this one started from an idle limiter; back to back it is slower, see Operating characteristics); this clip is 30 s because the waiting is cut and sped up. The clock in the corner shows real elapsed time.*

## What it does

An 11-node agent reads what you sent, updates the pantry, searches a 250-recipe corpus, scores each recipe against what you have, and picks one. When nothing is cookable it says so instead of inventing something.

**A real recommendation** (photo of a fridge plus "What can I cook for dinner tonight? Something light."; 14 items identified, 10 candidates considered):

> Kumpir is the best available match. The closest alternative was Boulangère Potatoes.

**A real refusal** ("I only have 15 minutes, what can I make?" against the demo pantry):

> None of the top candidates are actually cookable with what's on hand right now. The closest is Moussaka (ingredient match 0.4625), missing: eggplant, greek yogurt, egg, parmesan. Buy those, or relax the cook-time/cuisine constraints to find something that better matches what's already available.

![The same UI when nothing is cookable: a "no cookable match" result that names the closest recipe and what it would take](mealsight/docs/media/demo-refusal.gif)

*The honest-refusal case, unedited apart from slowing the playback (a real run of 8 s).*

Refusal is the common state with a sparse pantry. The evaluation counts a correct refusal as a pass and a wrongly refused satisfiable request as a failure.

## Architecture

```mermaid
flowchart TB
    UI["React frontend<br/>REST + WebSocket"]
    subgraph API["FastAPI"]
        direction LR
        REST["REST routers"]
        WS["WebSocket stream"]
    end
    subgraph Agent["LangGraph agent: 11 sequential nodes"]
        direction LR
        N1["validate_input"] --> N2["perceive<br/>vision / audio / text"] --> N3["merge"] --> N4["update_pantry"] --> N5["get_context"] --> N6["search_recipes"] --> N7["match_rank"] --> N8["reason"] --> N9["generate_output"] --> N10["record_outcome"] --> N11["present"]
    end
    subgraph MCP["3 MCP servers over stdio: 46 tools"]
        direction LR
        RE["recipe_engine: 7 tools"]
        PM["pantry_manager: 28 tools"]
        UIN["user_intelligence: 11 tools"]
    end
    subgraph DB["3 SQLite databases"]
        direction LR
        RDB[("recipes.db")]
        PDB[("pantry.db")]
        UDB[("user_intelligence.db")]
    end
    subgraph Ext["External providers"]
        direction LR
        MIS["Mistral ministral-14b-2512 (vision)<br/>ministral-8b-2512 (extraction, reasoning)"]
        GRQ["Groq whisper-large-v3-turbo<br/>voice"]
        OWM["OpenWeatherMap<br/>weather, optional"]
    end
    UI -->|POST /api/recommend| REST
    WS -.->|progress events| UI
    REST --> Agent
    Agent -.->|stream| WS
    Agent -->|tool calls| MCP
    Agent -->|model and weather calls| Ext
    RE --> RDB
    PM --> PDB
    UIN --> UDB
```

Three perception modalities feed one agent: photos go to the vision model, voice memos to Whisper, and text to an extraction model that pulls out ingredients, dietary restrictions and avoid lists. The agent reaches recipe, pantry and user data through the MCP servers, and progress streams to a React 18 + TypeScript + Vite frontend over a WebSocket.

## How a run works

`POST /api/recommend` returns a session id; the client subscribes to `/ws/{session_id}`. A real photo-plus-text trace, condensed (offsets from the POST, 65 messages in all):

```
+ 0.09s  node_start       perceive
+ 0.09s  ingredient_found Analyzing your photo...  /  Reading your request...
+ 2.57s  ingredient_found Waiting for the rate limit, not computing: the free tier allows 2 requests a minute (one every 30s). About 28s to go.
+ 9.93s  ingredient_found Found 14 item(s) in your photo.
+31.45s  node_complete    perceive
+31.5s   merge, update_pantry, get_context, search_recipes, match_rank (10 recipe_match events, 0.5 s in total)
+31.90s  node_start       reason
+34.40s  node_start       Waiting for the rate limit ... About 26s to go.     (every 2.5 s, counting down)
+61.92s  node_start       Asking the model to weigh the candidates against your pantry, history and context.
+64.21s  recommendation   Kumpir is the best available match...
+64.32s  complete                                                     total 64.3 s, longest gap 2.51 s
```

Nearly all of the 64 seconds is rate-limit waiting (in an earlier run of the same flow: 58.5 s waiting, 7.8 s API time).

## Evaluation

Five dimensions, 152 cases (counted 2026-12-29: 30 + 55 + 32 + 15 + 20; Dimension 4 is reported as two entries over the same 15 cases, one of them with no model call). Thresholds were fixed before each dimension's first run and never changed. Expected answers were derived by hand before running the system (later corrections are dated and documented). Dimensions 4 and 5 run on throwaway databases, with the real ones hashed before and after. Every run is pinned to 16:00, because the pipeline reads the clock (below).

| # | Dimension | Cases | Score | Threshold | Result |
|---|---|---|---|---|---|
| 1 | Ingredient recognition from photos | 30 | 0.548 (F1) | 0.60 | **FAIL** (known; inside its tolerance) |
| 2 | Constraint satisfaction, verified by ingredient | 55 | 1.000 | 1.00 hard, 0.50 soft | PASS |
| 3 | Match accuracy (no model calls) | 32 | 1.000 | 1.00 | PASS |
| 4 | Freshness prioritization: mechanics (no model calls) | 15 | 1.000 | 1.00 | PASS |
| 4 | Freshness prioritization: end-to-end outcome | 15 | 1.000 | 0.80 | PASS |
| 5 | Personalization | 20 | 1.000 | 0.80 | PASS |

Backend 3,900 tests, frontend 825 (counted 2026-12-31).

The table is the last recorded scorecard (2026-12-26). Between 2026-12-29 and 2026-12-31 the match key, the protein definition, the staples rule, the modifier rules and three of the evaluation's own scorers changed (see below and [docs/EVALUATION.md](mealsight/docs/EVALUATION.md) section 3c), so a re-run was in progress when this was written; the baseline is re-recorded only after its numbers have been read.

**Why Dimension 1 fails.** The 0.60 threshold was set against `mistral-medium-2505` (mean F1 0.64). Mistral retired that model and the medium tier is unavailable on this account's free plan. The reachable replacements, `ministral-8b-2512` and (since 2027-01-02) `ministral-14b-2512`, score about 0.49 to 0.55 depending on the scorer and tie each other; three prompt variants all scored lower, so the gap is the model tier, not the wording. Qwen on Groq scored 0.094 higher but stops at about 63 photos a day, so it was not chosen (the comparison is in [docs/SCOPE_AND_TRADEOFFS.md](mealsight/docs/SCOPE_AND_TRADEOFFS.md) and [docs/VISION_FINDINGS.md](mealsight/docs/VISION_FINDINGS.md)). Caveats, including that Dimension 2 was re-baselined after its first run (20/30), are in [docs/EVALUATION.md](mealsight/docs/EVALUATION.md).

**What these numbers describe.** One scorecard, `run_1798341095` (2026-12-26, commit `c18b625`, clean tree, clock pinned, no unmeasured cases). The baseline's scores and all its provenance hashes were recorded together from it, never the hashes alone. It supersedes the measurements of 2026-12-11 and 2026-12-12, and three things the suite got wrong about itself were fixed in the same pass, each of which changes what a 1.000 means:

- **Dimension 2 was a tautology for five restrictions.** For vegetarian, vegan, dairy-free, gluten-free and nut-free it verified recommendations against the same corpus tags the filter used, so it would have scored 1.000 with every tag wrong. It now verifies by ingredient with its own word list, deliberately not imported from the matcher. On the old corpus that check flags 45 tag/ingredient contradictions across 36 recipes; the old check flagged none. The two word lists are structurally independent, but both were written in one session. They agree on every tagged recipe, which also means neither knows what the author didn't think of. **Dimension 5 reads the same tags for the same five restrictions and has the same weakness; it is not yet fixed.**
- **The score depended on the hour.** `get_context_signals` read the wall clock and derived a meal type: 15:00 to 16:59 is "snack" and includes desserts, 17:00 onward is "dinner" and excludes them. Dimension 4 scored 15/15 at 16:20 and 12/15 at 18:01 on identical code, and CI fires at arbitrary times, so the suite was never reproducible. It is now pinned to 16:00 with `MEALSIGHT_NOW`, a deliberate testability seam that does nothing unless set. **Freshness at dinner hours is therefore untested** (the cases were written for the snack window), and **Dimensions 2 and 5 are not established as clock-independent**: both have only ever run in snack hours.
- **A provider failure was scored as a system failure.** A Mistral 429 on one extraction call became a freshness failure. A case that ends in a provider error after its retries is now **unmeasured**: left out of the score and counted, and a dimension with more than two of them fails outright.

Dimension 4 is two entries because one mixed a check that can be exact (the expiring and waste lists, every freshness flag and the ranking, with the model calls stubbed) with one that depends on a model. Dimension 1 moved from 0.5423 to 0.5478 with nothing it reads changed (same photos, prompt, model and synonym table), which is the model variance the earlier runs showed. Method, history and the exact hashes: [docs/EVALUATION.md](mealsight/docs/EVALUATION.md) sections 2 and 3b.

CI gates on **regression** against a committed baseline, not on the overall verdict, which would be permanently red. A dimension below its recorded level, or a broken safety invariant, fails. Dimension 3 runs on every pull request ([docs/CI.md](mealsight/docs/CI.md)).

## Bugs the evaluation found

Each passed its unit tests: the code was correct and was never called correctly, or with the wrong data.

| Bug | Found by | What it would have caused |
|---|---|---|
| Avoid lists were unenforced (prompt text only) | Dimension 2 | A nut dish served to a nut-free request if the model ignored a prompt line |
| `match_rank` discarded dietary restrictions | Dimension 3 | Greek yogurt offered to a dairy-free user as a mayonnaise substitute |
| Untagged restrictions were dead filters (12 of 17) | Dimension 2 audit | Requests like peanut-free matched zero recipes and were refused, not protected |
| Saved profile restrictions ignored entirely | Dimension 5 | A vegetarian profile was served salmon; a saved nut allergy would have been dropped too |
| Cuisine learning dead in production (case mismatch: `Italian` looked up as `italian`) | Dimension 5 | Learned cuisine preferences never changed a ranking outside tests |
| Dimension 2 verified dietary tags against the tags the filter used | Review of the check | It would have scored 1.000 with every tag wrong; on the old corpus the ingredient check flags 45 contradictions across 36 recipes |
| 45 dietary tags contradicted their own ingredients (gluten-free on Lasagne, nut-free on a recipe with hazelnuts) | Dimension 2, once it checked ingredients | A user relying on a tag could be served a recipe that broke the restriction |
| The freshness bonus paid full credit for expired food | Dimension 4 | 28 recipes on the live pantry earned it for that reason alone |
| The suite scored differently by hour (15/15 at 16:20, 12/15 at 18:01) | Dimension 4 | Not reproducible; CI fires at arbitrary times |
| Nutrition about 4x too high (scaled after dividing by servings) | Evaluation work | Per-serving figures roughly four times too high |
| Reasoning made unsupported claims in 7 of 10 runs | Manual faithfulness check ([VISION_FINDINGS §7](mealsight/docs/VISION_FINDINGS.md)) | Pantry items attributed to recipes that lack them ("uses chicken"; it has none) |
| MCP subprocesses did not inherit the environment | First clean-checkout CI run | Servers fail to start when keys come from real environment variables (CI, Docker); a local `.env` hid it |
| Rate limiter blocked finished calls behind another call's wait | Real WebSocket trace | A photo result ready at about 9 s arrived at about 30 s |
| "garlic clove" did not match "garlic" | Dimension 3 | 25 of 250 recipes under-scored a pantry holding garlic |
| "stock cube" did not match "stock" | Dimension 3 | Stock cubes could not satisfy a recipe needing stock (`can_cook` false) |
| Three of five evaluation dimensions graded with the system's own output (Dimension 2's tags, Dimension 5's tags and protein function, Dimension 4's normalizer) | Audit for the same shape as the Dimension 2 tautology | Dimension 5 called all 250 recipes aligned when every one was tagged vegetarian (99 by ingredient); Dimension 4 agreed with the system that "Unsalted Butter" is not butter |
| The match key damaged what was typed ("Crème fraîche" became `cr me fra che`; "Meat looks like ham or pork" became "meat look like ham or pork"; "strawberries in container" became `strawberry in`) | Manual test session | Accented, hedged and container-worded names never matched; 5 of 8 names the session overlay called "garbled vision output" were the pipeline's own damage |
| Egg was the protein of 63 of 250 recipes, including 41 of 60 desserts | Taste insights read "egg made up 100% of your meals" | Six copies of one list picked proteins for users; stock and fish sauce made chicken and fish; beans, lentils and chickpeas never matched |
| A clean clone could not start the app | Walking the README from an empty directory | `.env.example` failed when copied as instructed; the grocery migration ran before the tables existed; a failed seed hung the terminal |

## Engineering decisions worth explaining

- **Factual reasoning is rendered from data, not written by the model.** A check of 10 real recommendations found an unsupported factual claim in 7. The failures were in what the model synthesized, never in what it quoted, so ingredient match, freshness, nutrition and context are now composed deterministically from the match data. I did not re-run the check afterwards and make no claim about the new rate. See `backend/mealsight/agent/reasoning_facts.py`.
- **Nutrition is computed for 192 of 250 recipes and withheld for the rest** (measured 2026-12-29). The recipe data gives many ingredients as a count (4 eggs, 2 large carrots) or a volume, not a weight, and no weight is invented: a line is weighed only from a source (the recipe's own stated weight, a published density or volume weight, or a USDA typical size, which is labelled "about" when used), a figure is shown only when at least half the ingredients could be weighed and no main ingredient is missing, and the withheld ones say which ingredients could not be measured. 25 recipes are fully covered; the other 167 shown figures are lower bounds and read "at least" (Grilled Mac and Cheese shows "at least 1,291 kcal" per serving with its bread and both cheeses unmeasured, because coverage is counted by ingredient line, not by weight). See [Where nutrition reaches](mealsight/docs/SCOPE_AND_TRADEOFFS.md).
- **Nutritional restrictions are disclosed, not enforced.** The nutrition figures are lower bounds at best, so they cannot be filtered on (an early measurement put a baked-potato dish at 13 g carbohydrate per serving and a tomato soup at 241 g, back when bare counts were weighed at an invented 100 g each). `low-carb`, `keto`, `low-sodium` and `low-fat` get an explicit "NOT ENFORCED" statement instead of a filter that would look authoritative and be wrong. Allergen and ingredient-based diets are enforced against ingredient lists.
- **A pantry row can carry a container size, and cooking then draws it down.** "1 jar" cannot be compared with "2 tbsp"; "1 jar, 450 g" can, and cooking takes grams (or millilitres) off what is left across all the containers, with the container count following. A size saved later changes what a container holds and never what is left. When a recipe line cannot be converted into the row's unit the receipt says so, names the unit that would work (a size in ml for a line in tsp), and offers a field for the size right there; the Pantry page has a bulk "Set sizes" strip for the rows that matter, and its edit form warns before a unit that cannot convert is chosen. On the author's pantry 13% of the matched recipe lines could be deducted before any sizes were entered, 44% after the top six rows and 74% once all 45 rows that matter had one (measured 2026-12-28 over 1,293 matched lines). Containers of different sizes show only what is left, not an average size that no container has.
- **Eggs and tins are used whole; most things are not.** One definition of what a cook takes (`amount_to_deduct`) serves the cook, the "have enough?" check and the meal plan's shopping list, so the three cannot disagree. An egg, can, tin, packet, sachet or stock cube is whole (half an egg takes one egg) and everything else is exact (a quarter of a tomato leaves 4 3/4). At one serving 99 of the corpus's 114 quantified lines of that kind are fractional, which is why a list that summed fractions and rounded the total up undercounted a household of one. A fractional egg or can cannot be created either: every path that writes a quantity refuses it, and a photo that "sees" 1.5 packets records 2 and says so.
- **A requested cuisine is answered or honestly refused, never quietly swapped.** When the only dish of the named cuisine cannot be cooked from the pantry, the result is the closest dish of that cuisine, what is missing, and one line offering the best dish you can cook now. "About your request" says which of three things happened: nothing of that cuisine is cookable ("only 1 of 250 recipes is Mexican and fits your dietary profile"), none fits your restrictions ("8 of 250 recipes are Jamaican, but none fits your dietary profile"), or the collection has none ("no Peruvian recipes"). A region such as North African is satisfied by any cuisine inside it, never the reverse. A numeric limit such as cook time still stretches, with a disclosure.
- **A grocery-list answer lapses when the need changes.** Buying a plan line, or taking it off the list, records the need it answered. On the next sync the answer stops applying if the plan's need grew, if the line left the plan and came back, or if the pantry no longer holds enough (compared to 0.01 g, and 1/16 for counts). The time the plan was worked out decides whether a purchase is already counted, and an unknown time counts as not counted: overstating a need costs a purchase, understating it costs a meal.
- **The provider layer survived a model retirement.** Model ids live in settings behind one abstraction, so the swap was mostly configuration plus re-measurement (which also exposed a scorer defect and a parsing defect, both fixed).
- **One rule decides when an egg is a recipe's protein, and one function serves every screen.** Egg was the protein of 63 of 250 recipes (25%, including 41 of 60 desserts) because six places shared one word list and ordered it by ingredient position; it is now 7 (Shakshuka, Chakchouka, Spanish Tortilla, Kafteji, French Omelette, Provençal Omelette Cake, Flamiche). An egg counts only when the recipe is not a dessert, has no baking signature (flour with sugar or a raising agent) and has no animal protein, tofu or legume to be the protein instead; otherwise the answer is "no protein identified" and 84 of 250 recipes say so (60 desserts, 21 with genuinely none, 2 that were missing a term and have it now, 1 whose corpus entry has no egg). Stocks, sauces and pastes never name a protein. See [docs/SCOPE_AND_TRADEOFFS.md](mealsight/docs/SCOPE_AND_TRADEOFFS.md), "What counts as a recipe's protein".
- **The match key folds accents and keeps what changes the food.** Accents fold ("crème" and "creme" are one ingredient), a vulgar fraction is a quantity and is dropped, an apostrophe joins and "&" is "and", verbs and words that only end in s are not plurals, and stripping a container word leaves no dangling preposition. For each modifier the test is whether someone holding the plain item could cook the recipe: "unsalted butter" and "semi-skimmed milk" are butter and milk, "dried apricots", "frozen yogurt" and "plain chocolate" are not apricots, yogurt or chocolate. Salted and unsalted stay apart for nutrition (11 mg sodium against 643 per 100 g), which matching treats as one. Details, and the calls that could go either way, are in [docs/KNOWN_ISSUES.md](mealsight/docs/KNOWN_ISSUES.md) #30 and #31.
- **Salt, pepper and plain cooking oils are assumed to be in the kitchen; flour, sugar, butter and spices are not.** A recipe blocked only by salt is not blocked, and a fridge photo holds none of them, but the recipe says "Check you have: olive oil" because they do run out. Flour and sugar define dishes, so assuming them would call a recipe cookable that is not, and a wrong "you can cook this" is worse than a missing one.
- **A newcomer is told what the app does before being asked anything.** The home page leads with the pitch; setup is a dismissible card that says what skipping costs; after a photo the page lists what was added against what the pantry held, and says when a single shelf is too little to make a meal ("Photograph your cupboard too"); a result that found a closest recipe says so and links it, and an empty pantry is named as the reason.
- **The evaluation grades with its own rules.** Dimensions 2, 4 and 5 ask what a recipe contains and whether it uses an item; each now answers from rules written for the evaluation (`eval/ownrules.py`, Dimension 2's ingredient lists), imported from nothing in the code under test, and a test breaks the system's rule to show the answer does not move.
- **Honest refusal is designed behavior.** "Nothing is cookable" names the closest recipe and what is missing, and passes the evaluation when correct.

## Operating characteristics

- **About 62 to 64 seconds per photo recommendation from an idle limiter, and slower back to back.** Three real WebSocket runs took 62 to 64 s, but each started with a full token bucket, so the first model calls did not wait: a first-run number, not a steady state. At steady state each model call waits about 30 s (the limit is 2 requests a minute, 0.033 a second): the evaluation's 105 text requests (two model calls each) averaged 59 to 60 s, and its photos (one vision call each) 29 s. A photo recommendation makes three calls, so back to back it should take about 90 s (derived from those figures, not timed end to end). Text-only took about 33 s from an idle limiter and about 60 s back to back. **The cost is the provider's limit, not compute**: Mistral cut its free tier mid-project to **2 requests and 40,000 tokens per minute**, measured from live response headers (it was 3.13 requests per second and 625,000 tokens per minute at the start). That is a demo, not an interactive tool; a paid tier removes the wait. Re-verify with `python -m eval.preflight` rather than trusting numbers written here.
- **The UI never goes silent for long.** Provider-calling stages send a progress line every 2.5 s, a countdown while queued behind the limiter. The longest gap in the trace was 2.51 s.
- **Cost:** a full evaluation run is about 467,000 tokens (466,559 in the recorded run), roughly 5 cents at the rate the earlier 426,000-token figure used, against a $10 monthly allowance (the account's figure) with pay-as-you-go disabled, so the project cannot incur charges. Throughput, not tokens, is the constraint: a full run took 1 h 46 min.

## Limitations and known gaps

- Single user by design: no authentication. Taste preferences (restrictions, dislikes, household size, cook time, protein, favourite cuisines) are kept per browser in localStorage and sent with each request; the pantry, meal history, grocery list and the rated-meal cuisine scores are one shared set on the server.
- The demo pantry is one pantry: 78 of 250 recipes are cookable from it (re-measured 2026-12-31; 73 on 2026-12-29, before salt, pepper and oils were assumed and the modifier rules moved; photo items, spices, and a hand-added section of kitchen basics), so passes speak to this pantry only. That count was 68 before water and ice stopped being treated as shoppable ingredients; on the author's live 80-row pantry the same change took cookable recipes from 6 to 13 of 250.
- Dimension 1 fails and will until a stronger vision model is reachable.
- The full evaluation cannot complete on the current rate limit, so it is manual-only (`eval-full.yml`). Dimension 3 still gates every PR.
- `d4_13`, the case where the reasoning step once overrode a correct freshness ranking, failed in all 7 recorded runs from 2026-11-06 to 2026-12-11 and in a 2026-12-26 dinner-hour re-run, and has passed in all 5 runs since. The cause of the change is not established.
- Freshness at dinner hours is untested, and at dinner hours an expiring ingredient whose only recipes are desserts is flagged and then matched to nothing (the search drops desserts at 17:00); the user is not told why. Dimensions 2 and 5 are not established as clock-independent. (Dimension 5 used to read corpus tags for five restrictions, the tautology Dimension 2 had; it now judges by ingredient.)
- The meal planner's ingredient-overlap term reduces the number of distinct ingredients to buy by 3.4% pooled (3.4% to 7.7% across the pantry states and histories tried), and its median effect is 0%: the typical plan sees no change. It helped in 35 of 100 scenarios, changed nothing in 41 and made the plan worse in 24 (`scripts/measure_overlap_effect.py`). The earlier "about 22%" is retracted.
- `cooking_skill` and `budget_sensitivity` have no code effect; they reach the model only as prompt text.
- Nutritional restrictions are disclosed, not enforced. Halal and kosher are partial: slaughter and certification cannot be verified.
- More in [docs/KNOWN_ISSUES.md](mealsight/docs/KNOWN_ISSUES.md).

**Multi-user would need**, as future work and not a plan: authentication and per-user data isolation, a database that handles concurrent writers, per-user locations, and a provider plan above one request every 30 seconds.

## Setup

**Prerequisites:** [uv](https://docs.astral.sh/uv/) (fetches the pinned Python 3.11) and Node 20.

**API keys** (copy `mealsight/.env.example` to `mealsight/.env` and put your keys in place of the two `replace-me` values. Every command below reads this file, including the offline seeding, so it has to exist first. Any text works to start the app, seed it and browse it; only recommendations and voice memos need real keys):

| Key | Where to get it | Needed for |
|---|---|---|
| `MISTRAL_API_KEY` | console.mistral.ai | vision, extraction, reasoning (required) |
| `GROQ_API_KEY` | console.groq.com | voice transcription (required to start) |
| `OPENWEATHER_API_KEY` | openweathermap.org | weather context (optional; the system degrades silently without it) |

**Backend**

```bash
cd mealsight/backend
uv sync
# Build the databases offline from the pinned recipe snapshot (or `uv run mealsight-seed` to fetch live from TheMealDB)
uv run python -m mealsight.seed.seed_all --from-snapshot
# Seed the demo pantry (88 rows) from test_data/demo_pantry.json (optional: the app also starts on an empty pantry).
# It refuses to run while ANY uvicorn or MealSight server is running on the machine, so stop those first.
PYTHONPATH=. uv run python ../scripts/reset_demo_pantry.py
uv run uvicorn mealsight.api.app:app --port 8000
```

A first start on a directory with no `data/` creates the three databases itself. `GET /health` reports `"degraded"` while the keys are placeholders (the providers are "down") and `recipe_database.status: "down"` until the seed step has run.

**Frontend** (second terminal; the dev server proxies `/api` and `/ws` to port 8000)

```bash
cd mealsight/frontend
npm ci
npm run dev        # http://localhost:5173
```

**Tests and checks**

```bash
cd mealsight/backend
uv run ruff check . ../scripts && uv run ruff format --check . ../scripts && uv run mypy --strict mealsight eval ../scripts && uv run pytest
cd ../frontend && npm run typecheck && npm run lint && npm run format:check && npm test && npm run build
```

**Evaluation**

```bash
cd mealsight/backend
PYTHONPATH=. uv run python -m eval dimension3     # free, under a second; needs the three env vars set, placeholders are fine
PYTHONPATH=. uv run python -m eval.preflight      # one call per provider; prints the live rate limits
PYTHONPATH=. uv run python -m eval                # all five: real API calls, about 1 h 45 min at the current rate limit (measured)
```

Scorecards land in `backend/eval/results/`; compare one with the baseline via `python -m eval.compare <scorecard>`.

## Tech stack

Python 3.11, FastAPI, LangGraph, FastMCP, SQLite (aiosqlite), Pydantic; React 18, TypeScript, Vite, Tailwind; Mistral, Groq, OpenWeatherMap, TheMealDB (recipe corpus); uv, ruff, mypy `--strict`, pytest (3,900 backend tests), vitest (825 frontend tests), GitHub Actions.

## More detail

| Document | What is in it |
|---|---|
| [docs/EVALUATION.md](mealsight/docs/EVALUATION.md) | Methodology, full results, caveats, every bug found |
| [docs/DEPLOYMENT.md](mealsight/docs/DEPLOYMENT.md) | Render + Vercel setup, manual steps, cold start on a free host, the rate limit as a deployment constraint |
| [docs/CI.md](mealsight/docs/CI.md) | Pipeline, regression gate, preflight, rate-limit impact |
| [docs/VISION_FINDINGS.md](mealsight/docs/VISION_FINDINGS.md) | Vision model choice, the retirement, the faithfulness check |
| [docs/vision_benchmark_report.md](mealsight/docs/vision_benchmark_report.md), [docs/vision_diagnostic_report.md](mealsight/docs/vision_diagnostic_report.md) | The original vision benchmark and diagnostics |
| [docs/KNOWN_ISSUES.md](mealsight/docs/KNOWN_ISSUES.md) | Deferred findings |
| [docs/API_REFERENCE.md](mealsight/docs/API_REFERENCE.md) | The 46 MCP tools, the REST routes and the WebSocket messages, generated from the code and checked by a test |
| [docs/SECURITY_AND_PRIVACY.md](mealsight/docs/SECURITY_AND_PRIVACY.md) | Keys, no authentication, where photos and audio go, what using the demo means |
| [frontend/README.md](mealsight/frontend/README.md) | Running, checking and navigating the frontend |
| [docs/WHAT_WENT_WRONG.md](mealsight/docs/WHAT_WENT_WRONG.md) | The defects that cost the most, by kind, and what changed: duplicated rules, data dropped, checks that could not fail, figures retracted |
| [docs/SCOPE_AND_TRADEOFFS.md](mealsight/docs/SCOPE_AND_TRADEOFFS.md) | What the project deliberately does not do, and why: scope decisions, not bugs |
| [backend/eval/README.md](mealsight/backend/eval/README.md) | Log of every evaluation run and correction |

## Licence

The source code is MIT ([LICENSE](LICENSE)). The bundled data is not covered by it: the recipe snapshot (TheMealDB), the
USDA-derived tables, the volume weights that cite King Arthur Baking, the 30 test photographs (Roboflow "aicook") and the
fonts and icons each keep their own terms, listed in [NOTICE](NOTICE).
