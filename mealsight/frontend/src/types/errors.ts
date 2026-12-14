// Mirrors mealsight/api/errors.py's own error_envelope() — the one
// error shape every failed API response returns, regardless of which
// endpoint or which exception produced it.

export interface ApiErrorEnvelope {
  code: string
  message: string
  trace_id: string | null
  /** plan_unsatisfiable only: the 0-based day that could not be filled. */
  day_index?: number
  /** plan_unsatisfiable only: single changes that would give a plan. Empty: nothing short of a different request will. */
  relaxations?: unknown[]
}
