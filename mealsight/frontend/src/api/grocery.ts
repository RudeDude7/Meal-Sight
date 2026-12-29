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
  /** When the plan's sections were worked out against the pantry (the plan result's evaluated_at). */
  evaluated_at?: string | null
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

/** One name checked against the list: the line it matches (the name as the list holds it) or null. */
export interface LineMatch {
  name: string
  line: string | null
  quantity_text: string | null
}

/** POST /api/grocery-list/{id}/match: read only. Which lines of the list these names match. */
export async function matchGroceryLines(listId: number, names: string[]): Promise<LineMatch[]> {
  const result = await apiRequest<{ matches: LineMatch[] }>(`/api/grocery-list/${listId}/match`, {
    method: 'POST',
    body: { names },
  })
  return result.matches
}

/**
 * POST /api/grocery-list/{id}/bought: takes lines off the list as bought, without touching the pantry. Only ever
 * sent when the user said so; photographing groceries never does it by itself.
 */
export async function markGroceryBought(
  listId: number,
  names: string[],
): Promise<{ list: GroceryList; bought: string[]; not_on_list: string[] }> {
  return apiRequest(`/api/grocery-list/${listId}/bought`, { method: 'POST', body: { names } })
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
