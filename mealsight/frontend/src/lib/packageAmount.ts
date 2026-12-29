import { canonicalUnit } from '@/lib/unitWords'
import type { PantryItem } from '@/types/pantry'

/** The units a label amount can be typed in. Anything here is stored as g (mass) or ml (volume). */
export const AMOUNT_UNITS = ['g', 'kg', 'oz', 'lb', 'ml', 'l'] as const

/** The amount units of a kind: g (mass: g, kg, oz, lb) and/or ml (volume: ml, l), in the order above. */
export function unitsOfKind(kinds: readonly ('g' | 'ml')[]): readonly string[] {
  const mass = new Set(['g', 'kg', 'oz', 'lb'])
  return AMOUNT_UNITS.filter((unit) => kinds.includes(mass.has(unit) ? 'g' : 'ml'))
}

export interface AmountDraft {
  /** Size of ONE container, as typed. Blank means "no amount", the item behaves as it always did. */
  size: string
  unit: string
}

/** Containers that hold something measured in a unit of weight or volume, and which of the two is likelier. */
const SOLID_CONTAINERS = ['bag', 'packet', 'pack', 'box', 'jar', 'tub', 'tin', 'can', 'sack']
const LIQUID_CONTAINERS = ['bottle', 'carton', 'jug']

/** Whether a unit names a container ("bag", "2 bottles") rather than a measure or a plain count. */
export function isContainerUnit(unit: string | null | undefined): boolean {
  return containerWord(unit) !== null
}

function containerWord(unit: string | null | undefined): string | null {
  const text = canonicalUnit(unit)
  return [...SOLID_CONTAINERS, ...LIQUID_CONTAINERS].includes(text) ? text : null
}

/** The unit a size is most likely in for this container: ml for a bottle or carton, g for a bag or jar. */
export function containerSizeUnit(unit: string | null | undefined): string {
  const word = containerWord(unit)
  return word !== null && LIQUID_CONTAINERS.includes(word) ? 'ml' : 'g'
}

export function blankAmount(): AmountDraft {
  return { size: '', unit: 'g' }
}

/** What is wrong with a typed amount, in words, or null (a blank amount is fine). */
export function amountError(draft: AmountDraft): string | null {
  if (draft.size.trim() === '') return null
  const size = Number(draft.size)
  if (Number.isNaN(size) || size <= 0)
    return 'The amount must be more than 0. Leave it blank if you don’t know it.'
  return null
}

/** The fields to send for a typed amount; none when it is blank. */
export function amountFields(draft: AmountDraft): {
  package_amount?: number
  package_amount_unit?: string
} {
  if (draft.size.trim() === '' || amountError(draft) !== null) return {}
  return { package_amount: Number(draft.size), package_amount_unit: draft.unit }
}

const trim = (n: number): string => String(Number(n.toFixed(1)))

/** "322 g", or "1.2 kg" / "1.5 l" once it is a thousand or more. */
export function formatAmount(value: number, unit: string): string {
  if (value >= 1000 && unit === 'g') return `${trim(value / 1000)} kg`
  if (value >= 1000 && unit === 'ml') return `${trim(value / 1000)} l`
  return `${trim(value)} ${unit}`
}

/**
 * A container this empty is running low: the red end of the bar, and the point at which the Grocery list offers to
 * re-buy it. The server's LOW_FULLNESS (mealsight/pantry/amounts.py) is the same number.
 */
export const LOW_FULLNESS = 0.15

// The bar's colour moves continuously from red (empty) through amber to green (full), using the app's own
// signal-negative, signal-active and signal-positive values (tailwind.config.js), so a half-full jar looks
// different from a full one and from a nearly empty one. Stops are fractions of full.
const RED = [0xb2, 0x3a, 0x2e] as const
const AMBER = [0xc7, 0x86, 0x2b] as const
const GREEN = [0x3f, 0x5b, 0x3e] as const
const AMBER_AT = 0.4
const GREEN_AT = 0.85

function mix(from: readonly number[], to: readonly number[], t: number): string {
  const channel = (i: number): number => Math.round(from[i]! + (to[i]! - from[i]!) * t)
  return `rgb(${channel(0)}, ${channel(1)}, ${channel(2)})`
}

/** Colour for a bar: red when nearly gone, amber around 40%, green from about 85% up, blended in between. */
export function fullnessColor(fullness: number): string {
  const f = Math.max(0, Math.min(1, fullness))
  if (f <= AMBER_AT) return mix(RED, AMBER, f / AMBER_AT)
  if (f >= GREEN_AT) return mix(GREEN, GREEN, 0)
  return mix(AMBER, GREEN, (f - AMBER_AT) / (GREEN_AT - AMBER_AT))
}

export interface FullnessView {
  fraction: number
  /** "322 g left of 450 g" (or "of 2 × 450 g" with more than one container). */
  text: string
  color: string
}

/** What to show for an item's remaining amount, or null for an item with no amount (it shows as it always did). */
export function fullnessView(item: PantryItem): FullnessView | null {
  const { remaining_amount: remaining, package_amount: size, package_unit: unit } = item
  if (remaining == null || size == null || !unit || item.fullness == null) return null
  // Containers of different sizes: the size and the count are averages, so neither is claimed. What is left is true.
  if (item.sizes_differ) {
    return {
      fraction: item.fullness,
      text: `${formatAmount(remaining, unit)} left`,
      color: fullnessColor(item.fullness),
    }
  }
  const containers = item.quantity ?? 1
  const total =
    containers > 1 ? `${trim(containers)} × ${formatAmount(size, unit)}` : formatAmount(size, unit)
  return {
    fraction: item.fullness,
    text: `${formatAmount(remaining, unit)} left of ${total}`,
    color: fullnessColor(item.fullness),
  }
}
