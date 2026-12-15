/** The recommendation the user is working toward (shared on the server, like the grocery list it feeds). */
export interface KeptRecommendation {
  session_id: string
  recipe_id: string
  recipe_name: string
  servings: number | null
  /** The grocery lines it contributed: what "N of M ingredients" counts. */
  item_names: string[]
  kept_at: string | null
}

/** GET /api/kept: the kept recommendation, and how close the pantry is to it as of now. */
export interface KeptStatus {
  kept: KeptRecommendation | null
  recipe_exists?: boolean
  /** The pantry has what the recipe needs, by the same rule a recommendation uses (can_cook). */
  ready?: boolean
  total?: number
  /** How many of the items it was kept for are now in the pantry. */
  have?: number
  still_needed?: string[]
  /** What the recipe needs now that it did not when it was kept: the pantry changed under it. */
  newly_missing?: string[]
  critical_missing?: string[]
  age_days?: number
  match_score?: number | null
  checked_in_ms?: number
}
