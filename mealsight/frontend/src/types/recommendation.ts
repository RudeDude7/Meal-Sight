// Mirrors mealsight/api/routers/recommend.py (RecommendationAccepted,
// _serialize_result's own field set) and the internal shapes
// mealsight/agent/nodes/reason.py and present.py build into
// state["top_recommendation"] / state["processing_trace"]. Those two
// are plain dicts on the wire (MealSightState types them as
// dict[str, Any]) rather than dedicated pydantic response models, so
// the fields below are typed from reading reason.py/present.py
// directly rather than from a schema — anything not read explicitly
// falls under the trailing index signature.

import type { ScaledRecipe, SubstitutionResult } from '@/types/recipe'
import type { GroceryList } from '@/types/pantry'
import type { NutritionResult } from '@/types/recipe'
import type { Sufficiency } from '@/types/sufficiency'

/** What POST /api/recommend returns immediately (202 Accepted). */
export interface RecommendationAccepted {
  session_id: string
  status: string
  websocket_url: string
}

export interface DimensionReasoning {
  applies: boolean
  reasoning: string
  /** Every dimension is composed from the pipeline's own data, so it cannot misstate it. */
  source?: 'data'
}

/** The six dimensions shown to the user (reason.py's _build_reasoning): all six rendered from data; the model's judgment reaches the user only as overall_summary, a sentence built from its verified priorities. */
export interface RecipeDecisionReasoning {
  chosen_recipe_id: string
  ingredient_match_reasoning: DimensionReasoning
  freshness_reasoning: DimensionReasoning
  nutrition_reasoning: DimensionReasoning
  variety_reasoning: DimensionReasoning
  context_reasoning: DimensionReasoning
  taste_reasoning: DimensionReasoning
  overall_summary: string
}

/**
 * state["top_recommendation"] — either a cookable pick or an
 * explanation of why nothing was recommended. Shape varies by
 * `available`; every other field is genuinely optional depending on
 * which branch of reason.py produced it (a model choice, a fallback
 * override, or no candidates at all).
 */
export interface TopRecommendation {
  available: boolean
  recipe_id?: string | null
  explanation?: string
  overall_summary?: string
  reasoning?: RecipeDecisionReasoning
  invalid_model_choice?: boolean
  invalid_choice_reason?: string
  overrode_uncookable_choice?: boolean
  overrode_disliked_choice?: boolean
  model_chosen_recipe_id?: string
}

export interface WasteCandidate {
  name: string
  days_overdue: number
  quantity: number | null
  unit: string | null
  log_waste_args: {
    item_name: string
    quantity_wasted: number | null
    unit: string | null
    reason: 'expired'
  }
}

/** One ingredient the frontend can show before a user confirms cooking. */
export interface MatchedIngredient {
  name: string
  quantity_display: string | null
  unit: string | null
}

export interface RankingEntry {
  recipe_id: string
  name: string | null
  match_score: number | null
  composite_score: number | null
  can_cook: boolean | null
}

export interface NodeTiming {
  node: string
  duration_ms: number
}

/** state["processing_trace"] — assembled by present.py, node 11. */
export interface ProcessingTraceEntry {
  node_timings: NodeTiming[]
  mcp_calls: Record<string, unknown>[]
  llm_calls: Record<string, unknown>[]
  ranking: RankingEntry[]
  errors: Record<string, unknown>[]
  retries: Record<string, unknown>[]
  relaxations: string[]
}

/**
 * The `result` field of GET /api/recommend/{session_id} once a run
 * completes — mealsight.api.routers.recommend._serialize_result's own
 * field set, flattening recipe_id onto the top level specifically so a
 * client has one obvious place to read it from before calling
 * POST /api/cook.
 */
/** One place the request could not be taken as stated (perception/models.py DetectedConflict). */
export interface DetectedConflict {
  field: string
  kind: 'modality' | 'restriction'
  reason: string
  requested?: string | null
  blocked_by?: string | null
}

/**
 * What the system understood from the request after merging every input with the saved profile
 * (mealsight.perception.models.UnifiedMealRequest, serialized). Lets a viewer or a debugger see the constraints a
 * recommendation was actually made under.
 */
export interface UnifiedRequest {
  available_ingredients: { name: string; verified: boolean; source: string; note: string | null }[]
  servings: number | null
  max_cook_time_minutes: number | null
  max_cook_time_is_default: boolean
  dietary_restrictions: string[]
  restrictions_from_profile: string[]
  cuisine_preference: string | null
  avoid_ingredients: string[]
  avoid_dishes: string[]
  mood_or_preference: string | null
  protein_preference: string | null
  protein_preference_is_default: boolean
  occasion: string | null
  modalities_received: string[]
  wanted_foods?: string[]
  use_up?: string[]
  conflicts_detected?: DetectedConflict[]
}

/**
 * What this run wrote to the pantry from a photo (mealsight/agent/nodes/update_pantry.py). Null or absent when
 * the run wrote nothing. Reported so a vision mistake is never written invisibly.
 */
export interface PantryUpdateSummary {
  identified_count: number
  added_count: number
  updated_count: number
  added_names: string[]
  updated_names: string[]
  /** What the pantry held before this photo, or null when that could not be read. */
  pantry_before_count?: number | null
  /** Each item the photo added, as stored (the amount may be unknown). */
  added?: { name: string; quantity: number | null; unit: string | null; text?: string | null }[]
  /** Each item the photo changed: what it held before and what it holds now. */
  updated?: {
    name: string
    before: number | null
    after: number | null
    unit: string | null
    before_text?: string | null
    after_text?: string | null
  }[]
  /** Counts the photo gave as a fraction of something used whole (1.5 packets), rounded to a whole one. */
  rounded?: { name: string; from: number; to: number | null }[]
}

export interface RecommendationResult {
  /** Services the run could do without but could not reach (history, habits): said to the user, not hidden. */
  service_notices?: string[]
  /** What the user asked for that did not get through as asked, one sentence each (request_audit.py). */
  request_notes?: string[]
  /**
   * Only when the cuisine the user named was kept although nothing of it is cookable: the best dish of any cuisine
   * they can cook now, offered as one dismissible line beside the closest-match result, never as the result.
   */
  escape_alternative?: {
    recipe_id: string
    name: string
    cuisine?: string | null
    cook_time_minutes?: number | null
    match_score?: number | null
  }
  /** Set when nothing the user sent could be used: the reason, in place of any recommendation. */
  refusal?: string
  pantry_update?: PantryUpdateSummary | null
  /** How many items the pantry holds as the run ended (after any photo was added). */
  pantry_count?: number
  /** How many of the candidates the run compared could be cooked as things stand. */
  cookable_count?: number
  /** Salt, pepper or oil lines of the chosen (or closest) recipe that were counted as on hand, not seen. */
  assumed_staples?: string[]
  unified_request?: UnifiedRequest
  final_response?: string
  top_recommendation?: TopRecommendation
  scaled_recipe?: ScaledRecipe
  grocery_list?: GroceryList
  /** Only on a run that found nothing cookable: the closest recipe, the one the grocery list is for. */
  closest_recipe?: { recipe_id: string; name: string; match_score?: number | null }
  nutrition_info?: NutritionResult
  processing_trace?: ProcessingTraceEntry[]
  stream_messages?: string[]
  matched_ingredients?: MatchedIngredient[]
  /** Is there enough of what you have, at the servings being cooked? Display only. */
  sufficiency?: Sufficiency
  /**
   * One entry per still-missing ingredient that had a real
   * find_substitutions lookup succeed — only present on the cookable
   * path, and only when at least one lookup actually returned
   * suggestions. See generate_output.py's own SUBSTITUTION_LOOKUP_LIMIT
   * (5) for why this can be a strict subset of every missing ingredient.
   */
  substitutions?: SubstitutionResult[]

  /**
   * Pantry items well past their estimated shelf life (more than
   * settings.expired_grace_days). Waste, not ingredients to use up; each
   * carries log_waste_args, the arguments for POST /waste. Never logged
   * automatically because logging deducts from the pantry.
   */
  waste_candidates?: WasteCandidate[]
  /** Flattened from top_recommendation.recipe_id when available. */
  recipe_id?: string
  /** Only on a run that found nothing cookable: what the "what if I had these" explorer re-matches. */
  explore?: ExploreContext
}

/** The shortlist and constraints of a no-cookable run; sent back unchanged to POST /api/recommend/explore. */
export interface ExploreContext {
  recipe_ids: string[]
  pantry_names: string[]
  dietary_restrictions: string[]
  avoid_terms: string[]
  avoid_dishes: string[]
  disliked_terms: string[]
}

/** One missing ingredient, ranked by what adding it (on top of what is ticked) would open up. */
export interface ExploreIngredient {
  name: string
  importance: 'critical' | 'important' | 'optional'
  needed_by: number
  unlocks_alone: number
  unlocks: string[]
}

export interface ExploreRecipe {
  recipe_id: string
  name: string
  cuisine: string | null
  cook_time_minutes: number | null
  match_score: number
  can_cook: boolean
  still_missing: string[]
  newly_cookable: boolean
  sufficiency?: Sufficiency | null
}

export interface ExploreResult {
  /** Recipes in the shortlist (pool_size), and how many are still searched after the diet, avoid-list and dislike checks (considered). */
  pool_size: number
  considered: number
  excluded: { name: string; reason: string }[]
  /** Shortlisted recipes with something disliked that were kept because every recipe left contains it. */
  kept_despite_dislike?: { name: string; reason: string }[]
  ticked: string[]
  dropped_ticks: { name: string; reason: string }[]
  unenforced_restrictions: string[]
  ingredients: ExploreIngredient[]
  cookable: ExploreRecipe[]
  cookable_before: number
  closest: ExploreRecipe[]
  elapsed_ms: number
}

export type RecommendationSessionStatus = 'pending' | 'running' | 'complete' | 'failed'

/** GET /api/recommend/{session_id} — the polling response. */
export interface RecommendationSessionResponse {
  session_id: string
  status: RecommendationSessionStatus
  result?: RecommendationResult
  error?: string
}
