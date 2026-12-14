import { apiRequest } from '@/api/client'
import { clientTimezone } from '@/lib/timezone'
import type { MealPlanRequest, MealPlanResult, PlanOptionsResponse } from '@/types/mealPlan'

/** POST /api/meal-plan — a real agent-layer orchestration call, not a fast proxy; see LoadingView usage on the Meal Plan page. */
export async function createMealPlan(
  request: MealPlanRequest,
  signal?: AbortSignal,
): Promise<MealPlanResult> {
  return apiRequest<MealPlanResult>('/api/meal-plan', {
    method: 'POST',
    body: { timezone: clientTimezone(), ...request },
    signal,
  })
}

/** POST /api/meal-plan/options: every recipe eligible for a day under the plan's settings. */
export async function getPlanOptions(
  request: Pick<
    MealPlanRequest,
    | 'dietary_restrictions'
    | 'max_cook_time_minutes'
    | 'avoid_ingredients'
    | 'disliked_ingredients'
    | 'exclude_recipe_ids'
  >,
  signal?: AbortSignal,
): Promise<PlanOptionsResponse> {
  return apiRequest<PlanOptionsResponse>('/api/meal-plan/options', {
    method: 'POST',
    body: { timezone: clientTimezone(), ...request },
    signal,
  })
}
