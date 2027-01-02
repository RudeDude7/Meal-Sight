import { describe, expect, it } from 'vitest'

import { foldAccents, foldForSearch } from '@/lib/foldAccents'

describe('foldAccents', () => {
  it('folds what a keyboard cannot type', () => {
    expect(foldAccents('jalapeño')).toBe('jalapeno')
    expect(foldAccents('Crème fraîche')).toBe('Creme fraiche')
    expect(foldAccents('Boulangère')).toBe('Boulangere')
    expect(foldAccents('Straße')).toBe('Strasse')
    expect(foldAccents('Ørsted')).toBe('Orsted')
  })
  it('leaves plain text and other scripts alone', () => {
    expect(foldAccents('sweet potato')).toBe('sweet potato')
    expect(foldAccents('味噌')).toBe('味噌')
  })
  it('foldForSearch makes a typed word and a stored word compare equal either way round', () => {
    expect(foldForSearch('CRÈME')).toBe(foldForSearch('creme'))
    expect(foldForSearch('jalapeno')).toBe(foldForSearch('Jalapeño'))
  })
})
