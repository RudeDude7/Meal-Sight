import { apiRequest } from '@/api/client'
import type {
  ConfirmItemInput,
  ConfirmOutcome,
  GroceryList,
  GroceryListItem,
  GroceryListSection,
  GrocerySuggestion,
} from '@/types/pantry'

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
  /** Days of the plan that could not be resolved to a recipe. The server refuses the update when this is above 0. */
  unresolved_days?: number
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

/** POST /api/grocery-list/items: adds one item by hand; the server works out its store section from the name. */
export async function addGroceryItem(
  name: string,
  quantity: number | null,
  unit: string | null,
): Promise<GroceryList> {
  return apiRequest<GroceryList>('/api/grocery-list/items', {
    method: 'POST',
    body: { name, quantity, unit },
  })
}

/** What an edit may change. A field left out is not touched; null clears it. */
export interface GroceryItemChanges {
  name?: string
  quantity?: number | null
  unit?: string | null
}

/** PATCH /api/grocery-list/{id}/items: renames an item or changes its quantity or unit. */
export async function editGroceryItem(
  listId: number,
  itemName: string,
  changes: GroceryItemChanges,
): Promise<GroceryList> {
  return apiRequest<GroceryList>(`/api/grocery-list/${listId}/items`, {
    method: 'PATCH',
    body: { item_name: itemName, ...changes },
  })
}

export interface RemovedItems {
  list: GroceryList
  /** Exactly what was removed: send it back to restoreGroceryItems to undo. */
  removed: GroceryListItem[]
}

/** POST /api/grocery-list/{id}/items/remove: removes the named items, or every ticked one. */
export async function removeGroceryItems(
  listId: number,
  which: { itemNames: string[] } | { checkedOnly: true },
): Promise<RemovedItems> {
  return apiRequest<RemovedItems>(`/api/grocery-list/${listId}/items/remove`, {
    method: 'POST',
    body: 'itemNames' in which ? { item_names: which.itemNames } : { checked_only: true },
  })
}

/** POST /api/grocery-list/{id}/items/restore: puts removed items back (undo). */
export async function restoreGroceryItems(
  listId: number,
  items: GroceryListItem[],
): Promise<GroceryList> {
  return apiRequest<GroceryList>(`/api/grocery-list/${listId}/items/restore`, {
    method: 'POST',
    body: { items },
  })
}

/** GET /api/grocery-list/suggestions: pantry items worth buying again, minus what is on the list or dismissed. */
export async function getGrocerySuggestions(timezone: string): Promise<GrocerySuggestion[]> {
  const result = await apiRequest<{ suggestions: GrocerySuggestion[] }>(
    '/api/grocery-list/suggestions',
    { query: { timezone } },
  )
  return result.suggestions
}

/** POST /api/grocery-list/suggestions/dismiss: "not now". Lasts while the item still qualifies. */
export async function dismissGrocerySuggestions(names: string[]): Promise<void> {
  await apiRequest<{ dismissed: number }>('/api/grocery-list/suggestions/dismiss', {
    method: 'POST',
    body: { names },
  })
}

export interface StockResult {
  list: GroceryList
  outcomes: ConfirmOutcome[]
  /** Lines that were already added earlier. */
  skipped: string[]
}

/** POST /api/grocery-list/{id}/stock: adds bought lines to the pantry (the one pantry add path). */
export async function stockGroceryItems(
  listId: number,
  items: ConfirmItemInput[],
  timezone: string,
): Promise<StockResult> {
  return apiRequest<StockResult>(`/api/grocery-list/${listId}/stock`, {
    method: 'POST',
    body: { items, timezone },
  })
}
