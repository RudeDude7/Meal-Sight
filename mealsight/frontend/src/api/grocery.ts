import { apiRequest } from '@/api/client'
import type { GroceryList, GroceryListSection } from '@/types/pantry'

/** GET /api/grocery-list */
export async function getGroceryList(listId?: number, signal?: AbortSignal): Promise<GroceryList> {
  return apiRequest<GroceryList>('/api/grocery-list', { query: { list_id: listId }, signal })
}

export interface PlanListRequest {
  plan_id: string
  start_date: string
  end_date: string
  day_count: number
  recipes: string[]
  sections: GroceryListSection[]
  /** Names ticked on the plan before it was confirmed (used when this replaces a different list). */
  checked_names: string[]
}

/** PUT /api/grocery-list/plan: makes the plan's shopping list the active list (updated in place for the same plan). */
export async function putPlanGroceryList(body: PlanListRequest): Promise<GroceryList> {
  return apiRequest<GroceryList>('/api/grocery-list/plan', { method: 'PUT', body })
}

/** POST /api/grocery-list/{id}/check: ticks or unticks one item; saved with the list. */
export async function setItemChecked(
  listId: number,
  itemName: string,
  checked: boolean,
): Promise<GroceryList> {
  return apiRequest<GroceryList>(`/api/grocery-list/${listId}/check`, {
    method: 'POST',
    body: { item_name: itemName, checked },
  })
}
