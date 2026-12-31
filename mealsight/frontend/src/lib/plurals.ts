/**
 * The ONE rule for saying a count beside a noun ("1 tomato", "2 tomatoes", "1 bunch", "2 bunches"), the web side of
 * mealsight/utils/plurals.py, line for line, over the shared vectors in test_data/plural_vectors.json (a test on each
 * side reads them). Anything that writes a number next to a word goes through here, so no screen has its own plural
 * rule and none can disagree with another.
 */
import {
  COUNT_WORD_LABELS as COUNT_WORDS,
  INVARIANT_UNITS as INVARIANT,
  IRREGULAR_SINGULARS,
  NO_PLURAL as NO_PLURAL_LIST,
  O_ES as O_ES_LIST,
} from '@/lib/unitData.generated'
import { canonicalUnit, singularizeWord } from '@/lib/unitWords'

const NO_PLURAL = new Set(NO_PLURAL_LIST)
const O_ES = new Set(O_ES_LIST)
const INVARIANT_UNITS = new Set(INVARIANT)
const COUNT_WORD_LABELS = new Set(COUNT_WORDS)
const IRREGULAR_PLURALS: Record<string, string> = Object.fromEntries(
  Object.entries(IRREGULAR_SINGULARS).map(([plural, singular]) => [singular, plural]),
)

export function pluraliseWord(word: string): string {
  if (NO_PLURAL.has(word)) return word
  const irregular = IRREGULAR_PLURALS[word]
  if (irregular !== undefined) return irregular
  if (word.endsWith('s') && !word.endsWith('ss')) return word
  if (O_ES.has(word)) return `${word}es`
  if (/(ss|x|ch|sh)$/.test(word)) return `${word}es`
  if (word.length > 1 && word.endsWith('y') && !'aeiou'.includes(word.charAt(word.length - 2))) {
    return `${word.slice(0, -1)}ies`
  }
  return `${word}s`
}

function withCase(original: string, word: string): string {
  if (
    original.length > 1 &&
    original === original.toUpperCase() &&
    original !== original.toLowerCase()
  ) {
    return word.toUpperCase()
  }
  if (original.charAt(0) !== original.charAt(0).toLowerCase()) {
    return word.charAt(0).toUpperCase() + word.slice(1)
  }
  return word
}

function lastWord(phrase: string): [string, string] {
  const at = phrase.lastIndexOf(' ')
  return at < 0 ? ['', phrase] : [phrase.slice(0, at + 1), phrase.slice(at + 1)]
}

export function pluralPhrase(phrase: string, quantity: number): string {
  if (quantity <= 1 || phrase === '') return phrase
  const [head, last] = lastWord(phrase)
  return head + withCase(last, pluraliseWord(last.toLowerCase()))
}

export function singularPhrase(phrase: string): string {
  if (phrase === '') return phrase
  const [head, last] = lastWord(phrase)
  return head + withCase(last, singularizeWord(last.toLowerCase()))
}

/** A counted thing's name beside its count: "Tomatoes" at 1 is "Tomato", "Egg" at 3 is "Eggs". */
export function nameLabel(name: string, quantity: number): string {
  return quantity <= 1 ? singularPhrase(name) : pluralPhrase(singularPhrase(name), quantity)
}

/** "1 item", "2 items", "0 items": a count and its noun, with the noun made to agree. */
export function countNoun(count: number, noun: string): string {
  const word = count === 1 ? noun : pluralPhrase(singularPhrase(noun), 2)
  return `${Number.isInteger(count) ? count : String(Number(count.toFixed(2)))} ${word}`
}

/** A unit word as it reads beside this quantity, however it was typed ("bunches" at 1 is "bunch"). */
export function unitLabel(unit: string | null | undefined, quantity: number): string {
  const text = (unit ?? '').trim()
  if (
    text === '' ||
    INVARIANT_UNITS.has(canonicalUnit(text)) ||
    COUNT_WORD_LABELS.has(text.toLowerCase())
  ) {
    return text
  }
  const [head, last] = lastWord(text.toLowerCase())
  return pluralPhrase(`${head}${singularizeWord(last)}`.trim(), quantity)
}

/** "2 bunches", "1 bunch", "3": an amount and its unit, in agreement. */
export function amountText(quantity: number, unit: string | null | undefined): string {
  const shown = Number.isInteger(quantity) ? String(quantity) : String(Number(quantity.toFixed(2)))
  const word = unitLabel(unit, quantity)
  return word === '' ? shown : `${shown} ${word}`
}
