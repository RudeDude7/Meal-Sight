// Mirrors mealsight/pantry/models.py.

import type { Importance } from '@/types/matching'

/** printed: typed from the pack. derived: made-on date plus a duration. estimated: a guess from a table. */
export type ExpirySource = 'estimated' | 'printed' | 'derived'

/** 'fresh' = comfortably inside its shelf life (above the expiring-soon window) and seen fresh; never expired food. */
export type FreshnessFilter = 'expiring_soon' | 'fresh' | 'all'

export type GrocerySection =
  'produce' | 'protein' | 'dairy' | 'bakery' | 'pantry' | 'frozen' | 'spices' | 'other'

/** The input shape for PATCH /api/pantry. */
/** What to show for a pantry item: the name as typed when there is one, else the stored name. */
export const itemLabel = (item: { name: string; display_name?: string | null }): string =>
  item.display_name ?? item.name

export interface PantryItemInput {
  name: string
  quantity: number | null
  unit: string | null
  category: string
  freshness_status?: string
}

/**
 * One row of the pantry table, as returned by GET /api/pantry.
 * days_remaining is null when estimated_shelf_days itself is unknown.
 */
export interface PantryItem {
  id: number
  /** The match key (normalised). Shown as typed via display_name when that is set. */
  name: string
  /** The name exactly as the user typed it; null when the typed name is the key itself or it came from a photo. */
  display_name?: string | null
  quantity: number | null
  unit: string | null
  category: string
  /** The condition a photo last observed ("fresh", "wilted"...): NOT date-based, and "fresh" for expired food. Use days_remaining. */
  freshness_status: string
  estimated_shelf_days: number | null
  days_remaining: number | null
  added_date: string
  last_seen_date: string
  source: string
  /** The date the countdown runs to, and where it came from (see mealsight/pantry/expiry.py). */
  expiry_date: string | null
  expiry_source: ExpirySource
  manufactured_date: string | null
  duration_value: number | null
  duration_unit: string | null
  /** What vision wrote for this row, kept even when the shown name was corrected. Null for hand-added rows. */
  vision_text?: string | null
  vision_uncertain?: boolean
  /**
   * A real amount for a packaged item: the size of ONE container and what is left across all of them, in g or ml.
   * All null for an item with no amount (it is shown and edited exactly as before). quantity stays the container
   * count. fullness is remaining as a fraction (0 to 1) of the containers on hand.
   */
  package_amount?: number | null
  package_unit?: 'g' | 'ml' | null
  remaining_amount?: number | null
  fullness?: number | null
  /** The containers were not all one size, so the size and the count are averages: show only what is left. */
  sizes_differ?: boolean
  /** The quantity as a person says it ("1 bunch", "2 bunches", "4 3/4 tomatoes"), made by the server. */
  quantity_text?: string | null
}

export interface PantryChangeDetail {
  name: string
  canonical_name: string
  action: 'added' | 'updated'
  quantity_after: number | null
}

/** A pre-existing pantry item not seen in a while. */
export interface FlaggedPantryItem {
  id: number
  name: string
  last_seen_date: string
  days_since_seen: number
}

export interface PantryUpdateResult {
  added_count: number
  updated_count: number
  flagged_count: number
  details: PantryChangeDetail[]
  flagged_items: FlaggedPantryItem[]
}

export interface RemovalDetail {
  name: string
  canonical_name: string
  found: boolean
  quantity_requested: number
  quantity_removed: number
  quantity_remaining: number
  discrepancy: number
  deleted: boolean
}

export interface RemovalResult {
  details: RemovalDetail[]
}

/** One pantry item flagged as expiring soon, sorted most-urgent first. */
export interface ExpiringItem {
  name: string
  quantity: number | null
  unit: string | null
  days_remaining: number
  suggested_action: string
  expiry_source?: ExpirySource
}

export interface GroceryQuantity {
  quantity: number | null
  unit: string | null
}

/** One grocery-list line: one canonical ingredient, aggregated across recipes. */
export interface GroceryListItem {
  name: string
  quantities: GroceryQuantity[]
  needed_for: string[]
  importance: Importance
  section: GrocerySection
  is_staple: boolean
  verify_note: string | null
  // Set when the pantry already covers this line by a substitute or a less specific item.
  covered_note?: string | null
  /** The plan days (YYYY-MM-DD) this line serves; empty or absent outside a dated plan. */
  needed_on?: string[]
  /** Water or ice: kept in the data, never shown as something to buy (see lib/assumedAvailable). */
  assumed_available?: boolean
  /** The quantities as a person says them ("2 potatoes"); absent on a list saved before it existed. */
  quantity_text?: string | null
  /** The same amount without the name ("5 units", "2"), shown beside the name rather than inside it. */
  amount_text?: string | null
  /** Added or edited by hand: the user's own line, which a meal plan keeps. */
  manual?: boolean
  /** What was bought is already in the pantry (added from this line). */
  stocked?: boolean
  /** Put on the list by keeping a recommendation: it stays through plan changes until that is cooked or dropped. */
  for_kept?: boolean
  /** Ticked as bought, then the confirmed plan changed and no longer needs it: kept so nothing bought vanishes. */
  dropped_from_plan?: boolean
  /** Ticked as bought, and the plan now needs more of it: the tick is kept, and this says to check. */
  quantity_increased?: boolean
  /** Added by a change to the confirmed plan after it was confirmed. */
  new_since_confirm?: boolean
  /** Bought in part: this is what is still needed of it, the rest of a purchase and not a new need. */
  remainder?: boolean
  checked: boolean
}

export interface GroceryListSection {
  section: GrocerySection
  items: GroceryListItem[]
}

/** What a plan-backed grocery list says about the meal plan it came from. */
export interface GroceryPlanInfo {
  plan_id: string
  start_date: string
  end_date: string
  day_count: number
  recipes: string[]
  /** Plan lines the user removed; they stay off the list when the plan is edited. */
  dismissed?: string[]
  /** Plan lines that were bought into the pantry: off the list while the pantry still holds them. */
  stocked?: string[]
}

/** A full grocery list, as returned by GET /api/grocery-list. */
/** What updating a confirmed plan's list changed, by name (mealsight/pantry/grocery.py reconcile_plan_list). */
export interface ReconcileSummary {
  /** Neither bought nor needed any more: taken off the list. */
  removed: string[]
  /** Ticked as bought but no longer in the plan: kept, and marked. */
  kept_bought: string[]
  /** Already in the pantry and no longer in the plan: the pantry keeps them. */
  in_pantry: string[]
  /** Newly needed since the plan was confirmed. */
  added: string[]
  /** Ticked as bought and now needed in a larger quantity: kept ticked, marked. */
  increased?: string[]
  /** Bought in part and back with what is still needed: the rest of a purchase, not a new need. */
  remainder?: string[]
}

export interface GroceryList {
  id: number
  status: string
  created_at: string
  sections: GroceryListSection[]
  /** Set when the list is a confirmed meal plan's shopping list; absent for a recommendation's. */
  plan?: GroceryPlanInfo | null
  /** Only on the answer to updating a confirmed plan's list: what that update did. */
  reconcile?: ReconcileSummary | null
  /** The plan's stocked lines the pantry no longer holds (worked out when the list is read): needed again. */
  stocked_released?: string[]
  /** Only on the answer to an undo: lines it did not put back because they were bought in the meantime. */
  not_restored?: string[]
}

export type WasteReason = 'expired' | 'spoiled' | 'didn_t_like' | 'too_much'

export type WasteTimeRange = 'this_week' | 'this_month' | 'all_time'

/** The input shape for POST /api/waste. */
export interface LogWasteInput {
  item_name: string
  quantity_wasted: number
  unit: string | null
  reason: WasteReason
}

/**
 * What POST /api/waste returns. insight is null unless this item has
 * now been logged as wasted the backend's own configured threshold
 * times or more (all-time) — see mealsight.pantry.waste.
 */
export interface WasteLogResult {
  id: number
  item_name: string
  canonical_name: string
  quantity_wasted: number
  unit: string | null
  reason: WasteReason
  logged_at: string
  removal: RemovalDetail
  insight: string | null
}

export interface MostWastedItem {
  item_name: string
  count: number
  dominant_reason: WasteReason
}

export interface WasteTrend {
  current_period_count: number
  previous_period_count: number
  change_pct: number | null
  message: string
}

/** What GET /api/waste returns. active_insights is always all-time, independent of time_range. */
export interface WasteStats {
  time_range: WasteTimeRange
  total_items_wasted: number
  most_wasted: MostWastedItem[]
  trend: WasteTrend
  active_insights: string[]
}

/** The fields PATCH /api/pantry/{id} may set. A field left out is left alone; `quantity: null` means "unknown". */
export interface PantryEditChanges {
  name?: string
  quantity?: number | null
  unit?: string | null
  category?: string
  /** The date printed on the pack, YYYY-MM-DD; null returns the item to the shelf-life estimate. */
  expiry_date?: string | null
  /** A manufacture date plus how long it lasts (all three together; all null clears it). */
  manufactured_date?: string | null
  duration_value?: number | null
  duration_unit?: string | null
  /** An amount per container and what is left, both in package_amount_unit; package_amount null stops tracking. */
  package_amount?: number | null
  remaining_amount?: number | null
  package_amount_unit?: string
}

/**
 * What an edit did. `name` is the STORED (canonical) name, which can differ from what was typed:
 * "Pork Loin" is stored as "pork". "merged" means the new name already belonged to another row and the two
 * became one (merged_into_id is the survivor, and `item` is the survivor).
 */
export interface PantryEditResult {
  action: 'updated' | 'merged' | 'unchanged'
  previous_name: string
  typed_name: string | null
  name: string
  merged_into_id: number | null
  item: PantryItem
  /** What the edit did that was not asked for in so many words (a size on an unknown quantity makes it 1). */
  notes?: string[]
}

export interface PantryDeleteOutcome {
  id: number
  name: string | null
  status: 'deleted' | 'not_found' | 'failed'
  error: string | null
}

/** POST /api/pantry/delete: every row's outcome, so a partial failure is reported row by row. */
export interface PantryDeleteResult {
  outcomes: PantryDeleteOutcome[]
  deleted_count: number
  not_found_count: number
  failed_count: number
}

/** What the pantry already holds under a proposed item's name. */
export interface ExistingStock {
  id: number
  quantity: number | null
  unit: string | null
  added_date: string
  /** The size of one container the row is tracked in (g or ml); null when it has no amount. */
  package_amount?: number | null
  package_unit?: string | null
}

/** One item vision proposed. Null means vision did not report it; nothing is guessed. */
export interface ProposedItem {
  name: string
  quantity: number | null
  unit: string | null
  category: string
  freshness: string | null
  confidence: 'high' | 'medium' | 'low' | null
  /** The shelf-life table's estimate, offered as an estimate and never written as a printed date. */
  estimated_shelf_days: number
  estimated_expiry_date: string
  existing: ExistingStock | null
  /** Vision's own words; `uncertain` when it hedged; `corrected_from` when a remembered correction renamed it. */
  vision_text?: string | null
  uncertain?: boolean
  corrected_from?: string | null
}

/** A remembered correction: when vision writes `vision_text`, the pantry says `name`. */
export interface PantryAlias {
  vision_key: string
  vision_text: string
  name: string
  updated_at: string
}

/** POST /api/pantry/scan: proposals and a single-use ticket. Nothing has been written. */
export interface GroceryScan {
  items: ProposedItem[]
  identified_count: number
  /** Enough items that the photo is a cluttered shelf, which vision reads far less accurately. */
  crowded: boolean
  as_of_date: string
  timezone: string
  scan_id: string
  note: string | null
  photo_quality: string
  /** True only when the vision service could not be reached or its answer was unusable. */
  vision_failed: boolean
}

/** One reviewed item. mode "add" puts the quantity on top of what is there; "replace" sets it. */
export interface ConfirmItemInput {
  name: string
  quantity: number | null
  unit: string | null
  category: string
  mode: 'add' | 'replace'
  expiry_date?: string | null
  manufactured_date?: string | null
  duration_value?: number | null
  duration_unit?: string | null
  vision_text?: string | null
  vision_confidence?: string | null
  /** The amount in ONE container, from the label, and its unit (any weight or volume unit). */
  package_amount?: number | null
  package_amount_unit?: string | null
  /** Only when stocking from the list: which line this purchase answers (never written to the pantry). */
  grocery_line?: string | null
}

export interface ConfirmOutcome {
  name: string
  stored_name: string | null
  status: 'added' | 'increased' | 'replaced' | 'failed'
  quantity_after: number | null
  error: string | null
}

/** POST /api/pantry/confirm: every item's outcome. next_scan_id is a fresh ticket for retrying failures. */
export interface ConfirmResult {
  outcomes: ConfirmOutcome[]
  added_count: number
  increased_count: number
  replaced_count: number
  failed_count: number
  next_scan_id?: string
}

export interface SuggestionReason {
  kind: 'low' | 'expired' | 'expiring'
  text: string
}

/** A pantry item worth buying again, and why: one entry per item however many reasons it has. */
export interface GrocerySuggestion {
  name: string
  reasons: SuggestionReason[]
}

/** A row that needs a container size before cooking can use it (GET /api/pantry/sizes-needed). */
export interface SizeNeed {
  id: number
  name: string
  quantity: number
  unit: string | null
  /** The quantity as a person says it ("1 bunch"), made by the server. */
  quantity_text?: string | null
  /** How many recipes have a line that a size would let come off this row. */
  recipes_affected: number
  /** The unit to start the size field in, and every unit that would convert. */
  size_unit: 'g' | 'ml'
  size_units: ('g' | 'ml')[]
}

/** GET /api/pantry/{id}/size-units: how well a size in g, and one in ml, would let recipes draw from a row. */
export interface SizeUnitFit {
  lines: number
  works: Record<string, number>
  cannot: Record<string, string[]>
}

export interface SizesNeededResponse {
  items: SizeNeed[]
  count: number
}
