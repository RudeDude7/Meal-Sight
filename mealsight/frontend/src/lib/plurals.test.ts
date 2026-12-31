import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { amountText, countNoun, nameLabel, unitLabel } from '@/lib/plurals'

// The same vectors the backend test reads (test_data/plural_vectors.json): the two sides cannot drift apart.
const VECTORS = JSON.parse(
  readFileSync(resolve(__dirname, '../../../test_data/plural_vectors.json'), 'utf8'),
) as {
  name_label: [string, number, string][]
  count_noun: [number, string, string][]
  unit_label: [string, number, string][]
}

describe('the one count-beside-a-noun rule', () => {
  it.each(VECTORS.name_label)(
    'a counted name agrees: %s at %s is %s',
    (name, quantity, expected) => {
      expect(nameLabel(name, quantity)).toBe(expected)
    },
  )
  it.each(VECTORS.count_noun)(
    'a count and its noun agree: %s %s is "%s"',
    (count, noun, expected) => {
      expect(countNoun(count, noun)).toBe(expected)
    },
  )
  it.each(VECTORS.unit_label)('a unit agrees: %s at %s is %s', (unit, quantity, expected) => {
    expect(unitLabel(unit, quantity)).toBe(expected)
  })
  it('writes an amount with its unit in agreement', () => {
    expect(amountText(1, 'pieces')).toBe('1 piece')
    expect(amountText(2, 'piece')).toBe('2 pieces')
    expect(amountText(3, null)).toBe('3')
    expect(amountText(250, 'g')).toBe('250 g')
  })
})

describe('no screen keeps its own plural rule', () => {
  it('writes no hedged plural ("serving(s)") and no bare count-and-unit template in what a person reads', async () => {
    const { readdirSync, statSync } = await import('node:fs')
    const files: string[] = []
    const walk = (dir: string): void => {
      for (const entry of readdirSync(dir)) {
        const path = resolve(dir, entry)
        if (statSync(path).isDirectory()) walk(path)
        else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) files.push(path)
      }
    }
    walk(resolve(__dirname, '..'))
    const offenders: string[] = []
    for (const file of files) {
      readFileSync(file, 'utf8')
        .split('\n')
        .forEach((line, index) => {
          const code = line.trim()
          if (code.startsWith('//') || code.startsWith('*') || code.startsWith('/*')) return
          if (/\w\((?:s|es)\)/.test(code) && !/\(\w+\)\s*=>/.test(code))
            offenders.push(`${file}:${index + 1}`)
          if (/\$\{[^}]*quantity[^}]*\}\$\{[^}]*unit/.test(code))
            offenders.push(`${file}:${index + 1}`)
        })
    }
    expect(offenders).toEqual([])
  })
})
