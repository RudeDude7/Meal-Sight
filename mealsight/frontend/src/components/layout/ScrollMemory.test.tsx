import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ScrollMemory } from '@/components/layout/ScrollMemory'
import { rememberScroll, savedScroll } from '@/lib/scrollMemory'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let go: (path: string) => void = () => undefined
function Nav() {
  const navigate = useNavigate()
  go = (path) => navigate(path)
  return null
}

beforeEach(() => {
  sessionStorage.clear()
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('scroll memory', () => {
  it('saves where a page was left and puts it back once the page is tall enough', async () => {
    const scrollTo = vi.fn()
    vi.spyOn(window, 'scrollTo').mockImplementation(scrollTo)
    Object.defineProperty(window, 'scrollY', { value: 640, configurable: true })
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    await act(async () => {
      root.render(
        <MemoryRouter initialEntries={['/pantry']}>
          <ScrollMemory />
          <Nav />
          <Routes>
            <Route path="*" element={<div />} />
          </Routes>
        </MemoryRouter>,
      )
    })
    await act(async () => go('/history')) // leaving /pantry while scrolled to 640
    expect(savedScroll('/pantry')).toBe(640)
    expect(scrollTo).toHaveBeenLastCalledWith(0, 0) // a page with nothing saved starts at the top

    Object.defineProperty(document.documentElement, 'scrollHeight', {
      value: 2000,
      configurable: true,
    })
    Object.defineProperty(window, 'innerHeight', { value: 800, configurable: true })
    await act(async () => go('/pantry'))
    await act(async () => {
      vi.advanceTimersByTime(300)
    })
    expect(scrollTo).toHaveBeenLastCalledWith(0, 640)
    act(() => root.unmount())
  })

  it('stores and returns positions per page', () => {
    rememberScroll('/a', 10)
    rememberScroll('/b', 99.6)
    expect(savedScroll('/a')).toBe(10)
    expect(savedScroll('/b')).toBe(100)
    expect(savedScroll('/never')).toBe(0)
  })
})
