/**
 * What a unit word IS, the same rule as the backend's mealsight/units.py (canonical_unit, comparison_unit) over the
 * same data (unitData.generated.ts, written by scripts/gen_unit_data.py): an alias resolves, otherwise the last word
 * is singularised, so "boxes" is "box", "bunches" is "bunch", "loaves" is "loaf" and "glass", "cress" and "citrus"
 * are left alone. A shared word list (test_data/unit_words.json) is checked on both sides.
 */
import {
  COMPARISON_FOLDS,
  COUNT_WORDS,
  DISCRETE_UNITS,
  INDIVISIBLE_UNITS,
  IRREGULAR_SINGULARS,
  NOT_PLURAL_WORDS,
  UNCOUNTABLE_EXCEPTIONS,
  UNIT_ALIASES,
} from './unitData.generated'

const ALIAS = new Map<string, string>(UNIT_ALIASES)
const UNCOUNTABLE = new Set([...UNCOUNTABLE_EXCEPTIONS, ...NOT_PLURAL_WORDS])

/** The backend's matching.normalize.singularize_word. */
export function singularizeWord(word: string): string {
  if (UNCOUNTABLE.has(word)) return word
  const irregular = IRREGULAR_SINGULARS[word]
  if (irregular !== undefined) return irregular
  if (word.length <= 3) return word
  if (word.endsWith('ies')) return `${word.slice(0, -3)}y`
  if (word.endsWith('oes')) return word.slice(0, -2)
  if (/(ches|shes|xes|sses)$/.test(word)) return word.slice(0, -2)
  if (word.endsWith('us')) return word
  if (word.endsWith('s') && !word.endsWith('ss')) return word.slice(0, -1)
  return word
}

export function canonicalUnit(text: string | null | undefined): string {
  const cleaned = (text ?? '')
    .trim()
    .toLowerCase()
    .replace(/\.+$/, '')
    .split(/\s+/)
    .filter(Boolean)
    .join(' ')
  const direct = ALIAS.get(cleaned)
  if (direct !== undefined) return direct
  const parts = cleaned === '' ? [''] : cleaned.split(' ')
  parts[parts.length - 1] = singularizeWord(parts[parts.length - 1] ?? '')
  const singular = parts.join(' ')
  return ALIAS.get(singular) ?? singular
}

export function comparisonUnit(text: string | null | undefined): string {
  const unit = canonicalUnit(text)
  const folded = COMPARISON_FOLDS[unit] ?? unit
  return COUNT_WORDS.includes(folded) ? 'count' : folded
}

/** The backend's is_discrete: a count, or a whole piece of something (clove, slice, can...). */
export function isDiscreteUnit(text: string | null | undefined): boolean {
  const unit = comparisonUnit(text)
  return unit === 'count' || DISCRETE_UNITS.includes(unit)
}

/** The backend's deduction.INDIVISIBLE_UNITS: a can, tin, packet or sachet is used whole. */
export function isIndivisibleUnit(text: string | null | undefined): boolean {
  return INDIVISIBLE_UNITS.includes(canonicalUnit(text))
}
