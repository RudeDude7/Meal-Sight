import { apiRequest } from '@/api/client'
import type { KeptRecommendation, KeptStatus } from '@/types/kept'
import type { GroceryList, GroceryListItem, GroceryListSection } from '@/types/pantry'

/** GET /api/kept: what is being worked toward and how close the pantry is (re-matched against the pantry now). */
export async function getKept(signal?: AbortSignal): Promise<KeptStatus> {
  return apiRequest<KeptStatus>('/api/kept', { signal })
}

export interface KeepRequest {
  session_id: string
  recipe_id: string
  recipe_name: string
  servings: number | null
  /** The recommendation's own grocery list: what it is missing. */
  sections: GroceryListSection[]
  /** True once the user has agreed to replace the recommendation already kept. */
  replace?: boolean
}

/** POST /api/kept: keeps it, and puts its missing items on the grocery list. 409 when another is already kept. */
export async function keepRecommendation(
  body: KeepRequest,
): Promise<{ kept: KeptRecommendation; list: GroceryList }> {
  return apiRequest('/api/kept', { method: 'POST', body })
}

/** POST /api/kept/drop: drops it on purpose; the items nothing was bought for leave the list. */
export async function dropKept(
  removeUnbought = true,
): Promise<{ list: GroceryList | null; removed: GroceryListItem[] }> {
  return apiRequest('/api/kept/drop', { method: 'POST', body: { remove_unbought: removeUnbought } })
}

/** POST /api/kept/finish: the kept recipe was cooked. */
export async function finishKept(): Promise<{ list: GroceryList | null }> {
  return apiRequest('/api/kept/finish', { method: 'POST' })
}
