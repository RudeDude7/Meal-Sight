// Mirrors mealsight/pantry/category.py's PANTRY_CATEGORIES: the eight values the backend's category rules
// can return, and the only ones the edit endpoint accepts. The first six also have a real shelf-life default
// (mealsight/pantry/shelf_life.py's CATEGORY_DEFAULTS); "spice" and "other" fall back to a conservative
// default. THIS LIST MUST STAY IN SYNC with PANTRY_CATEGORIES (a backend test pins that tuple).
export const PANTRY_CATEGORIES = [
  'protein',
  'vegetable',
  'fruit',
  'dairy',
  'grain',
  'condiment',
  'spice',
  'other',
] as const

export type PantryCategory = (typeof PANTRY_CATEGORIES)[number]
