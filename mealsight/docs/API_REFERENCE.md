# API reference

**Generated** by `scripts/gen_api_reference.py` from the code. Do not edit by hand: a backend test
(`tests/test_api_reference.py`) fails when this file differs from what the script writes. To refresh it, run
`PYTHONPATH=. python ../scripts/gen_api_reference.py` from `mealsight/backend`.

46 MCP tools (recipe-engine 7, pantry-manager 28, user-intelligence 11), 52 REST operations, 1 WebSocket endpoint(s), 8 WebSocket message types.

## MCP tools

Three FastMCP servers run as stdio subprocesses of the API. The agent and the REST layer call them; nothing
outside the backend does. Descriptions are the first paragraph of each tool's docstring.

### recipe-engine (7 tools)

| Tool | Parameters | What it does |
|---|---|---|
| `calculate_nutrition` | `recipe_id: str, servings: int` | Sums per-ingredient nutrition (calories, protein, carbs, fat, fiber, sodium) PER SERVING for one recipe at the requested servings (ingredient quantities are scaled from the recipe's own servings_base to `servings`,... |
| `find_substitutions` | `ingredient_name: str, reason: str='unavailable', dietary_restrictions: list[str] \| None=None` | Suggests substitutes for one ingredient, ranked minimal flavor-impact first. Use this when match_ingredients reports a missing (or partially-matched) ingredient and a stand-in is needed, or whenever a user asks "what... |
| `get_recipe` | `recipe_id: str` | Fetches one recipe in full: every ingredient (name, quantity, unit, importance, raw_measure), every instruction step in order, cook time, difficulty, servings_base, dietary_tags, and image_url. Use this once a... |
| `get_recipe_by_ingredients` | `ingredients: list[str], minimum_match_percentage: float \| None=None, mode: str='uses_list'` | Reverse search: given a list of ingredients (typically the pantry), returns recipes ranked by how well they use THAT LIST — the opposite direction from search_recipes (which filters by constraints, then optionally... |
| `match_ingredients` | `recipe_id: str, available_ingredients: list[str], dietary_restrictions: list[str] \| None=None, avoid_ingredients: list[str] \| None=None` | Checks whether a specific recipe is actually makeable with a given list of available ingredients (a pantry, or whatever a vision model just identified in a photo) — this is the ingredient-matching step search_recipes... |
| `scale_recipe` | `recipe_id: str, target_servings: int` | Scales a recipe's ingredient quantities from its base serving count to target_servings, formatted for a human to read directly (e.g. "1/4 cup", never "0.25 cups"; countable items like garlic cloves round to a whole... |
| `search_recipes` | `dietary_filters: list[str] \| None=None, max_cook_time: int \| None=None, cuisine: str \| None=None, meal_type: str \| list[str] \| None=None, max_results: int=20, pantry_ingredients: list[str] \| None=None` | Searches the recipe database by hard filters and returns compact summaries (id, name, cuisine, meal_type, cook_time_minutes, dietary_tags) — NOT full recipes and NOT ingredient-matched against any pantry... |

### pantry-manager (28 tools)

| Tool | Parameters | What it does |
|---|---|---|
| `add_grocery_item` | `name: str, quantity: float \| None=None, unit: str \| None=None` | Adds one item by hand to the active grocery list (starting a list if there is none). The store section is worked out from the name the way the pantry works out an item's category; quantity and unit are optional. A... |
| `confirm_pantry_items` | `items: list[ConfirmItem], timezone: str \| None=None` | Writes groceries the user has reviewed and confirmed, each independently, and reports each one's outcome. |
| `create_grocery_list` | `missing_by_recipe: list[RecipeMissingIngredients], persist: bool=True` | Builds one deduplicated, store-organized grocery list from every recipe's missing ingredients, and persists it as the new active list. Call this after match_ingredients (from the recipe-engine server) has identified... |
| `delete_pantry_items` | `item_ids: list[int]` | Deletes pantry rows by id, each independently, and reports every row's outcome. |
| `dismiss_grocery_suggestions` | `names: list[str]` | Records "not now" for these suggested items. The dismissal lasts while the item still qualifies and is dropped when it stops (restocked, used up), so it can be offered again the next time. Returns {"dismissed": n}. |
| `drop_kept_recommendation` | `remove_unbought: bool=True` | Drops the kept recommendation on purpose. Its items nothing was bought for leave the list (returned as "removed"); bought ones stay. Returns {"list", "removed"}. |
| `edit_grocery_item` | `list_id: int, item_name: str, changes: dict[str, Any]` | Changes one item on a grocery list. changes may hold name, quantity and/or unit; a key present with null clears that field. The item becomes manual (a plan will not overwrite it) and moves to the right section if a... |
| `edit_pantry_item` | `item_id: int, changes: dict[str, Any], timezone: str \| None=None` | Edits one pantry row by its id, setting ABSOLUTE values (unlike update_pantry, which adds a quantity). |
| `finish_kept_recommendation` | `` | The kept recipe was cooked: the commitment is done. Its lines stay on the list, no longer its own. |
| `flag_expiring` | `days_threshold: int \| None=None, timezone: str \| None=None` | Returns pantry items that need attention soon, sorted by urgency (already-expired items first), each with a suggested_action ("use today", "freeze to extend", "past its estimated shelf life — check it, and discard it... |
| `forget_pantry_alias` | `vision_key: str` | Forgets one remembered correction, so the next photo shows what vision wrote again. |
| `get_grocery_list` | `list_id: int \| None=None` | Fetches one grocery list. Omit list_id to get the most recently created active list — use this form for "what's on my grocery list" style questions. Pass a specific list_id to fetch a particular past list. |
| `get_grocery_suggestions` | `timezone: str \| None=None` | The pantry items the user will probably need to buy again: a container nearly empty (15% or less), or an item expired or close to expiry. One entry per item with its reasons. Items already on the grocery list and... |
| `get_kept_recommendation` | `` | The recommendation being worked toward, or {"kept": null}. |
| `get_pantry` | `category: str \| None=None, freshness_filter: str \| None=None, search: str \| None=None, timezone: str \| None=None` | Reads back what's currently believed to be in the pantry, with days_remaining computed per item. Use this to answer "what do I have" or "do I have X" questions, or before deciding what a recipe is still missing. |
| `get_waste_stats` | `time_range: str` | Returns waste statistics for time_range ("this_week", "this_month", or "all_time"): total_items_wasted (a count of logged waste events in the window, not a quantity sum — quantities can be in incompatible units),... |
| `keep_recommendation` | `info: KeptRecommendation, sections: list[GroceryListSection], replace: bool=False` | Keeps a recommendation: records it as the one the user is working toward and adds its missing items (sections, the recommendation's own grocery list) to the active grocery list, tagged for_kept. A confirmed meal plan... |
| `list_pantry_aliases` | `` | Lists the corrections this installation remembers for hedged photo readings. |
| `log_waste` | `item_name: str, quantity_wasted: float, unit: str \| None, reason: str` | Logs one instance of item_name being thrown out and DEDUCTS quantity_wasted from the pantry in the same call — a user throwing something out has already lost it, so there is no separate "now remove it" step; this... |
| `mark_grocery_bought` | `list_id: int, names: list[str]` | Takes these lines off the list as bought, WITHOUT adding anything to the pantry (the items are already there). Only at the user's say-so. Returns {"list", "bought", "not_on_list"}. |
| `match_grocery_lines` | `list_id: int, names: list[str]` | Read only: which lines of this grocery list each name matches (the name as the pantry would store it). Returns {"matches": [{"name", "line", "quantity_text"}, ...]}; line is null when nothing on the list matches. |
| `remove_grocery_items` | `list_id: int, item_names: list[str] \| None=None, checked_only: bool=False` | Removes the named items from a grocery list, or every ticked item with checked_only. Returns {"list": the whole list, "removed": the items exactly as they were}: pass "removed" to restore_grocery_items to undo. |
| `remove_items` | `items: list[RemovalItem], recipe_name: str \| None=None` | Decrements pantry quantities for items actually consumed. |
| `restore_grocery_items` | `list_id: int, items: list[GroceryListItem]` | Puts removed items back on a grocery list, with their tick and section as they were (the undo of remove_grocery_items). An item already back on the list is left alone. Returns the whole list. |
| `set_grocery_item_checked` | `list_id: int, item_name: str, checked: bool=True` | Ticks (or unticks) one item on one grocery list, saved with the list. An item_name not on the list changes nothing. Returns the updated list, or a not_found error when list_id matches no list. |
| `set_plan_grocery_list` | `plan: GroceryPlanInfo, sections: list[GroceryListSection], checked_names: list[str] \| None=None, evaluated_at: str \| None=None` | Makes a confirmed meal plan's shopping list THE active grocery list. |
| `stock_grocery_items` | `list_id: int, items: list[ConfirmItem], timezone: str \| None=None` | Adds bought grocery lines to the pantry, through the same path as every other add (confirm_pantry_items): a name already in the pantry gets the quantity added (mode "add") or set (mode "replace"), a unit that does... |
| `update_pantry` | `items: list[PantryItemInput]` | Records what's currently in the pantry — typically the output of a vision analysis pass over a fridge/pantry photo, but any source of "here's what's on hand right now" works. |

### user-intelligence (11 tools)

| Tool | Parameters | What it does |
|---|---|---|
| `check_repetition` | `recipe_id: str, check_window_days: int \| None=None` | Checks whether recommending recipe_id right now would repeat something too recent — an exact repeat of this recipe, the same protein appearing too often, or the same cuisine dominating the check window (in that... |
| `get_context_signals` | `current_time: datetime \| None=None, day_of_week: int \| None=None` | Returns situational hints for right now (or for a given current_time/day_of_week, to check a different moment): what meal_type this hour usually is, a plain-language complexity_ suggestion for today's day of week... |
| `get_interaction_history` | `days_back: int \| None=30, limit: int=50` | Returns the most recent recommendation requests within days_back, most recent first, capped at limit — every request and its outcome, not just confirmed cooks (see get_meal_history for that narrower record). |
| `get_meal_history` | `days_back: int \| None=14, cuisine_filter: str \| None=None, rating_filter: int \| None=None` | Returns meals cooked in the last days_back days (default 14: the recommender's "lately" window; pass null for every meal ever logged), most recent first. cuisine_filter and rating_filter are both plain, optional... |
| `get_taste_insights` | `time_range: str` | Behavioral analytics over cooking history for time_range ("this_week", "this_month", or "all_time"): total meals cooked, most-cooked cuisine, average rating, protein_variety_score (a 0.0-1.0 evenness measure over... |
| `get_user_profile` | `` | Reads the full user profile: dietary_restrictions, disliked_ingredients, preferred_cook_time_minutes, household_size, protein_preference, cooking_skill, budget_sensitivity, and cuisine_preferences (a {cuisine: score}... |
| `log_meal` | `recipe_id: str \| None, recipe_name: str, cuisine: str \| None, meal_type: str \| None, date: date_, rating: int \| None=None, servings_made: int \| None=None, ingredients_used: list[str] \| None=None, notes: str \| None=None` | Records one cooked meal. |
| `rate_meal` | `meal_id: int, rating: int \| None` | Rates (or re-rates, or — passing rating=null — clears the rating of) an already-logged meal, then recomputes cuisine/protein preference scores from every currently-rated meal in meal_history. |
| `record_interaction` | `trace_id: str \| None, modalities: list[str], text_input: str \| None, voice_transcript: str \| None, ingredients_summary: str \| None, merged_constraints: dict[str, Any] \| None, recommended_recipe_id: str \| None, recommended_recipe_name: str \| None, any_cookable: bool, top_match_score: float \| None, final_response: str \| None` | Records one completed recommendation request and its outcome — called by the agent's own present node (the last node in the graph) for EVERY run, regardless of outcome, including a run that found nothing cookable or... |
| `remove_preference` | `preference_type: str, value: str` | Removes one entry from an additive preference list and returns the full, updated profile — the only way to shrink dietary_restrictions or disliked_ingredients, since update_preferences only ever appends. |
| `update_preferences` | `preference_type: str, value: Any` | Writes one preference and returns the full, updated profile. |

## REST routes

| Method | Path | Operation | What it does |
|---|---|---|---|
| POST | `/api/cook` | Cook |  |
| GET | `/api/grocery-list` | Get Grocery List |  |
| POST | `/api/grocery-list/items` | Add Item | Adds one item by hand to the active list; its store section is worked out from the name. |
| PUT | `/api/grocery-list/plan` | Put Plan Grocery List | Makes the plan's shopping list the active grocery list (updating it in place for the same plan_id). |
| GET | `/api/grocery-list/suggestions` | Get Suggestions | Pantry items worth buying again (nearly empty, or expired or close), minus what is on the list. |
| POST | `/api/grocery-list/suggestions/dismiss` | Dismiss Suggestions | "Not now": these stay off the suggestions while they still qualify. |
| POST | `/api/grocery-list/{list_id}/bought` | Mark Bought | Takes these lines off the list as bought, without touching the pantry. Only ever called when the user said so: photographing groceries never does it on its own. |
| POST | `/api/grocery-list/{list_id}/check` | Check Grocery Item | Ticks or unticks one item; saved with the list. |
| PATCH | `/api/grocery-list/{list_id}/items` | Edit Item | Renames an item or changes its quantity or unit (it then counts as the user's own line). |
| POST | `/api/grocery-list/{list_id}/items/remove` | Remove Items | Removes items, or every ticked one. The response carries what was removed, for an undo. |
| POST | `/api/grocery-list/{list_id}/items/restore` | Restore Items | Puts removed items back (the undo of a remove). |
| POST | `/api/grocery-list/{list_id}/match` | Match Lines | Read only: which lines of this list each name matches. Nothing is changed. |
| POST | `/api/grocery-list/{list_id}/stock` | Stock Items | Adds bought lines to the pantry through the one pantry add path, and marks them stocked. |
| GET | `/api/history` | Get History |  |
| POST | `/api/history/{meal_id}/rate` | Rate Meal |  |
| GET | `/api/insights` | Get Taste Insights |  |
| GET | `/api/interactions` | Get Interactions |  |
| GET | `/api/kept` | Get Kept | The kept recommendation and how far the pantry is from it. {"kept": null} when there is none. |
| POST | `/api/kept` | Keep | Keeps this recommendation and puts its missing items on the grocery list (a confirmed plan keeps its list). |
| POST | `/api/kept/drop` | Drop | Drops the commitment on purpose. |
| POST | `/api/kept/finish` | Finish | The kept recipe was cooked. |
| POST | `/api/meal-plan` | Create Meal Plan |  |
| POST | `/api/meal-plan/options` | Meal Plan Options | Every recipe eligible for a day of this plan (restrictions held, cookable first), to choose from. |
| GET | `/api/pantry` | Get Pantry | `timezone` (the viewer's IANA zone) decides what "today" is for days_remaining. The response says which date and zone it counted from (as_of_date, timezone), so a page can show the date the numbers mean. |
| PATCH | `/api/pantry` | Update Pantry |  |
| POST | `/api/pantry/add` | Add Pantry Item | Adds one hand-typed item through the same checked path as the grocery capture (a name that is only packaging words, a bad unit or a bad date is refused with the reason), adding to the quantity when the pantry already... |
| GET | `/api/pantry/aliases` | List Aliases | The corrections remembered for hedged photo readings. |
| DELETE | `/api/pantry/aliases/{vision_key}` | Forget Alias | Forgets one remembered correction. |
| POST | `/api/pantry/confirm` | Confirm Groceries | Writes the items the user reviewed, and reports each item's outcome. |
| POST | `/api/pantry/delete` | Delete Pantry Items | Deletes the given rows by id and returns each row's outcome (deleted, not_found, failed), so a partial failure is visible to the caller. |
| GET | `/api/pantry/expiring` | Get Expiring Pantry Items | flag_expiring's own real suggested_action strings ("use today", "freeze to extend", ...) previously existed only as an MCP tool with no REST route — added here, thin-proxy style like every other endpoint in this... |
| POST | `/api/pantry/scan` | Scan Groceries | Reads a photo of groceries and PROPOSES pantry items. Writes nothing. |
| GET | `/api/pantry/sizes-needed` | Sizes Needed Route | The rows that need a container size before cooking can use them, most used first, each with how many recipes have a line that a size would let come off it. Computed from the pantry as it is and the whole recipe... |
| DELETE | `/api/pantry/{item_id}` | Delete Pantry Item | Deletes one row by id. Resolves by id and not by name-plus-quantity, so a row whose quantity is unknown (vision often cannot tell) deletes like any other. |
| PATCH | `/api/pantry/{item_id}` | Edit Pantry Item | Sets absolute values on one row (name, quantity, unit, category). PATCH /api/pantry, on the collection, stays add-only: it is for sightings, where "add this much more" is the right meaning. |
| GET | `/api/pantry/{item_id}/size-units` | Size Units Route | Which container units (g, ml) the recipes can be drawn from this row in: for each, how many of the recipe lines that use the ingredient it converts, and the recipe units that it cannot. The edit form warns from this... |
| DELETE | `/api/profile` | Remove Profile Preference | Removes one entry from dietary_restrictions or disliked_ingredients — the only additive fields, and the only ones this can shrink. remove_preference is a no-op (returns the profile unchanged), not an error, when... |
| GET | `/api/profile` | Get Profile |  |
| PATCH | `/api/profile` | Update Profile |  |
| POST | `/api/profile/dislike-check` | Dislike Check | Which of these ingredient names the user has marked as a dislike, so every shopping list can say so beside the line. One matcher (mealsight.matching.avoid): the one that keeps dislikes out of ranking. |
| GET | `/api/recipes/by-ingredients` | Get Recipe By Ingredients | mode "uses_list" (default): recipes ranked by how much of the SUPPLIED list they use, for a short list ("recipes using onion"); minimum_match_percentage defaults to 0.6. mode "cookable": recipes the supplied items... |
| GET | `/api/recipes/search` | Search Recipes |  |
| GET | `/api/recipes/{recipe_id}` | Get Recipe |  |
| GET | `/api/recipes/{recipe_id}/pantry-check` | Get Pantry Check | What cooking this recipe now would meet: {"pantry_count", "can_cook", "missing_ingredient_names", "assumed_staples"}. The same match a recommendation and a plan day use, run against the pantry as it is. It is how a... |
| GET | `/api/recipes/{recipe_id}/scaled` | Get Scaled Recipe | {"recipe": get_recipe, "scaled": scale_recipe, "nutrition": calculate_nutrition or null}. |
| POST | `/api/recommend` | Start Recommendation |  |
| POST | `/api/recommend/explore` | Explore What If | Re-matches the result's shortlist against the pantry plus the ticked ingredients. |
| GET | `/api/recommend/{session_id}` | Get Recommendation |  |
| GET | `/api/waste` | Get Waste Stats |  |
| POST | `/api/waste` | Log Waste |  |
| GET | `/health` | Health | Three distinct answers. "healthy" (200): every server is up and the providers are reachable. "starting" (200, deliberately): the process is up and the MCP servers are still being brought up in the background, so a... |
| GET | `/livez` | Livez | Liveness only: the process is up and serving, nothing else, on purpose. /health probes the model providers and returns 503 when one is down: right for a visitor-facing status, wrong for a host's restart check (a... |

## WebSocket

Endpoint: `/ws/{session_id}`. A run is started over REST, which returns a session id; the client then subscribes here
and receives the run's messages as JSON text frames. The socket is not origin-checked
(`docs/KNOWN_ISSUES.md`, item 3). An unknown session id gets an `error` message and the socket is closed.

Every message carries `type`, `version` (currently 1), `session_id` and `timestamp`, plus the fields below.

| `type` | Model | Extra fields | What it is |
|---|---|---|---|
| `node_start` | `NodeStartMessage` | `node`: `str`, `detail`: `str \| None` | A node began, OR (when `detail` is set) a node that is still running has a progress update. The second use is how a long wait inside a node (for example the reasoning call queued behind the free-tier rate limit)... |
| `node_complete` | `NodeCompleteMessage` | `node`: `str`, `duration_ms`: `float` |  |
| `ingredient_found` | `IngredientFoundMessage` | `modality`: `Literal['vision', 'audio', 'text']`, `message`: `str` | perceive's own per-modality progress event — see that node's own docstring for why "ingredient_found" is the type used for all three modalities (vision/audio/text), not just vision specifically. |
| `recipe_match` | `RecipeMatchMessage` | `recipe_id`: `str`, `name`: `str \| None`, `match_score`: `float \| None`, `can_cook`: `bool \| None` |  |
| `recommendation` | `RecommendationMessage` | `recipe_id`: `str \| None`, `summary`: `str`, `available`: `bool` |  |
| `stream_token` | `StreamTokenMessage` | `token`: `str`, `index`: `int \| None` | Defined for schema completeness (message envelopes must validate against their schemas regardless of whether every type is ever actually emitted) — reason (node 8) does NOT emit this type today. mealsight.providers... |
| `error` | `ErrorMessage` | `code`: `str`, `message`: `str` |  |
| `complete` | `CompleteMessage` | `result`: `dict[str, Any]` |  |
