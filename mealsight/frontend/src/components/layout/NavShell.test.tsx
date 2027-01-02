import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { NavShell } from '@/components/layout/NavShell'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock('@/components/layout/BackendWakingNotice', () => ({ BackendWakingNotice: () => null }))

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

function mount(): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() =>
    createRoot(host).render(
      <MemoryRouter>
        <NavShell />
      </MemoryRouter>,
    ),
  )
  return host
}

describe('the bottom tab bar', () => {
  const bar = (page: HTMLElement): HTMLElement =>
    [...page.querySelectorAll('nav')].find((n) => n.className.includes('fixed')) as HTMLElement

  it('shows "Grocery" where the full label would wrap, and keeps the full name for assistive tech', () => {
    const link = bar(mount()).querySelector('a[href="/grocery-list"]') as HTMLElement
    expect(link.textContent?.trim()).toBe('Grocery')
    expect(link.getAttribute('aria-label')).toBe('Grocery List')
  })

  it('never lets a label wrap', () => {
    for (const span of bar(mount()).querySelectorAll('a span')) {
      expect(span.className).toContain('whitespace-nowrap')
    }
  })
})
