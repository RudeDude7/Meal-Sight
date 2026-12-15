import { afterEach, describe, expect, it, vi } from 'vitest'

import { readJson, removeKey, storageWorks, writeJson } from '@/lib/persist'

const string = (v: unknown): string | null => (typeof v === 'string' ? v : null)

afterEach(() => {
  vi.restoreAllMocks()
  localStorage.clear()
  sessionStorage.clear()
})

describe('persist', () => {
  it('keeps a value, checked on the way back, in either area', () => {
    expect(writeJson('k', 'hello', 'local')).toBe('ok')
    expect(readJson('k', 'local', string)).toBe('hello')
    expect(readJson('k', 'session', string)).toBeNull()
    removeKey('k', 'local')
    expect(readJson('k', 'local', string)).toBeNull()
  })

  it('treats damaged or wrongly shaped storage as nothing there', () => {
    localStorage.setItem('k', '{not json')
    expect(readJson('k', 'local', string)).toBeNull()
    localStorage.setItem('k', JSON.stringify(42))
    expect(readJson('k', 'local', string)).toBeNull()
  })

  it('reports a full quota instead of throwing', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError')
    })
    expect(writeJson('k', 'x', 'local')).toBe('full')
    expect(storageWorks('local')).toBe(false)
  })

  it('works, reading nothing and writing nothing, when storage is blocked', () => {
    vi.spyOn(window, 'localStorage', 'get').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    expect(readJson('k', 'local', string)).toBeNull()
    expect(writeJson('k', 'x', 'local')).toBe('unavailable')
    expect(() => removeKey('k', 'local')).not.toThrow()
    expect(storageWorks('local')).toBe(false)
  })
})
