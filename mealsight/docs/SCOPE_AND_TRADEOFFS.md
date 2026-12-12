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
- **Dimension 1 fails at 0.488 against a 0.60 threshold, and the threshold was kept.** It was set against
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
  stock and so on); 68 of 250 recipes are cookable from it under the gap rule (9 from the photos and spices alone).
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

- **The pantry fixture is one pantry** (68 of 250 recipes cookable; the recorded Dimension 2, 4 and 5 scores were measured on an older, sparser one); about twenty of Dimension 2's thirty original
  recommendations came from the same six recipes.
- **Dimension 2 was re-baselined after the fact.** The first run scored 20/30 with 0 violations. Three expectations were then found to
  be wrong against the pantry and corrected, one changed by design, and the pipeline changed too. Original values are kept, but 20/30
  to 55/55 is not a blind result, and it is reported that way.
- **The vision benchmark and production use different prompts.** The benchmark used a pipe-delimited output; production uses
  a JSON variant. They were never compared directly, so Dimension 1 measures a near neighbour of what ships.
- **Expectations are hand-derived.** That keeps them independent of the system under test, which is the strength. The cost
  is coverage: 15 to 55 cases per dimension, so one case moves Dimension 4 by 0.067.

## Features that are present but shallow

- **`cooking_skill` and `budget_sensitivity` are stored and have no code effect.** They reach the model only as a line of prompt
  text. This is a limitation, not a choice: nothing in ranking or filtering reads them.
- **The reasoning step can override a correct freshness ranking.** Dimension 4 measures this at 1 case in 15 (d4_13: the
  ranking puts Mince Pies first because it uses the expiring butter; the model chooses Pancakes). It fails identically in
  every run. Fixing it means deciding how far the final choice may depart from the ranking, and that has not been decided.
