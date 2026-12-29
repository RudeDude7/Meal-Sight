import { apiRequest, apiRequestMultipart } from '@/api/client'
import { clientTimezone } from '@/lib/timezone'
import type {
  ConfirmItemInput,
  ConfirmResult,
  ExpiringItem,
  FreshnessFilter,
  GroceryScan,
  PantryDeleteResult,
  PantryEditChanges,
  PantryAlias,
  PantryEditResult,
  PantryItem,
  PantryItemInput,
  PantryUpdateResult,
  RemovalResult,
  SizesNeededResponse,
  SizeUnitFit,
} from '@/types/pantry'

export interface GetPantryParams {
  category?: string
  freshness_filter?: FreshnessFilter
  search?: string
}

export interface PantryResponse {
  items: PantryItem[]
  count: number
  /** The date days_remaining was counted from, and the zone it was counted in. */
  as_of_date?: string
  timezone?: string
}

/** GET /api/pantry */
export async function getPantry(
  params: GetPantryParams = {},
  signal?: AbortSignal,
): Promise<PantryResponse> {
  return apiRequest<PantryResponse>('/api/pantry', {
    query: { ...params, timezone: clientTimezone() },
    signal,
  })
}

/** PATCH /api/pantry — add/update pantry items. */
export async function updatePantry(
  items: PantryItemInput[],
  signal?: AbortSignal,
): Promise<PantryUpdateResult> {
  return apiRequest<PantryUpdateResult>('/api/pantry', { method: 'PATCH', body: { items }, signal })
}

/** GET /api/pantry/sizes-needed: the rows that need a container size before cooking can use them, most used first. */
export async function getSizesNeeded(signal?: AbortSignal): Promise<SizesNeededResponse> {
  return apiRequest<SizesNeededResponse>('/api/pantry/sizes-needed', { signal })
}

/** GET /api/pantry/{item_id}/size-units: which container units (g, ml) the recipes can be drawn from this row in. */
export async function getSizeUnits(itemId: number, signal?: AbortSignal): Promise<SizeUnitFit> {
  return apiRequest<SizeUnitFit>(`/api/pantry/${itemId}/size-units`, { signal })
}

/** PATCH /api/pantry/{item_id}: set absolute values on one row (the collection PATCH above only ever adds). */
export async function editPantryItem(
  itemId: number,
  changes: PantryEditChanges,
  signal?: AbortSignal,
): Promise<PantryEditResult> {
  return apiRequest<PantryEditResult>(`/api/pantry/${itemId}`, {
    method: 'PATCH',
    query: { timezone: clientTimezone() },
    body: changes,
    signal,
  })
}

/** POST /api/pantry/delete: delete rows by id; the result says which were deleted and which were not. */
export async function deletePantryItems(
  ids: number[],
  signal?: AbortSignal,
): Promise<PantryDeleteResult> {
  return apiRequest<PantryDeleteResult>('/api/pantry/delete', {
    method: 'POST',
    body: { ids },
    signal,
  })
}

/** GET /api/pantry/aliases: the corrections remembered for hedged photo readings. */
export async function listAliases(signal?: AbortSignal): Promise<{ aliases: PantryAlias[] }> {
  return apiRequest<{ aliases: PantryAlias[] }>('/api/pantry/aliases', { signal })
}

/** DELETE /api/pantry/aliases/{vision_key}: forget one remembered correction. */
export async function forgetAlias(visionKey: string, signal?: AbortSignal): Promise<void> {
  await apiRequest(`/api/pantry/aliases/${encodeURIComponent(visionKey)}`, {
    method: 'DELETE',
    signal,
  })
}

/** DELETE /api/pantry/{item_id} */
export async function deletePantryItem(
  itemId: number,
  signal?: AbortSignal,
): Promise<RemovalResult> {
  return apiRequest<RemovalResult>(`/api/pantry/${itemId}`, { method: 'DELETE', signal })
}

export interface ExpiringPantryResponse {
  items: ExpiringItem[]
  count: number
}

/** GET /api/pantry/expiring — flag_expiring's own real suggested_action strings. */
export async function getExpiringPantryItems(
  daysThreshold?: number,
  signal?: AbortSignal,
): Promise<ExpiringPantryResponse> {
  return apiRequest<ExpiringPantryResponse>('/api/pantry/expiring', {
    query: {
      ...(daysThreshold !== undefined ? { days_threshold: daysThreshold } : {}),
      timezone: clientTimezone(),
    },
    signal,
  })
}

/**
 * POST /api/pantry/scan: photograph groceries, and get back items vision PROPOSES. Writes nothing. The Home page
 * merges what vision finds straight into the pantry; this is the deliberate counterpart, for a shopping trip.
 */
export async function scanGroceries(photo: File, signal?: AbortSignal): Promise<GroceryScan> {
  const formData = new FormData()
  formData.set('image', photo)
  formData.set('timezone', clientTimezone())
  return apiRequestMultipart<GroceryScan>('/api/pantry/scan', formData, signal)
}

/**
 * POST /api/pantry/add: add one hand-typed item (with an optional expiry) through the same checked path as the
 * grocery capture. A refused item (a bad name, unit or date) rejects with the reason in the ApiError message.
 */
export async function addPantryItem(
  item: ConfirmItemInput,
  signal?: AbortSignal,
): Promise<ConfirmResult> {
  return apiRequest<ConfirmResult>('/api/pantry/add', {
    method: 'POST',
    body: { item, timezone: clientTimezone() },
    signal,
  })
}

/** POST /api/pantry/confirm: write the items the user reviewed. The ticket is spent whatever the outcome. */
export async function confirmGroceries(
  scanId: string,
  items: ConfirmItemInput[],
  signal?: AbortSignal,
): Promise<ConfirmResult> {
  return apiRequest<ConfirmResult>('/api/pantry/confirm', {
    method: 'POST',
    body: { scan_id: scanId, items, timezone: clientTimezone() },
    signal,
  })
}
