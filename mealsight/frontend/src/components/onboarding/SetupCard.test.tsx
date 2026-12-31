import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { SetupCard } from '@/components/onboarding/SetupCard'
import { BrowserProfileContext } from '@/lib/browserProfileContext'
import { EMPTY_PROFILE } from '@/lib/browserProfile'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const hosts: HTMLElement[] = []
afterEach(() => hosts.splice(0).forEach((h) => h.remove()))

function render(skip: () => void): HTMLElement {
  const host = document.createElement('div')
  document.body.append(host)
  hosts.push(host)
  act(() =>
    createRoot(host).render(
      <BrowserProfileContext.Provider
        value={{
          profile: EMPTY_PROFILE,
          onboarding: 'unseen',
          save: vi.fn(),
          skip,
          clear: vi.fn(),
        }}
      >
        <SetupCard />
      </BrowserProfileContext.Provider>,
    ),
  )
  return host
}

const press = (page: HTMLElement, label: string): void => {
  const button = [...page.querySelectorAll('button')].find((b) => b.textContent === label)
  act(() => button?.click())
}

describe('the setup card', () => {
  it('says what leaving it costs', () => {
    expect(render(vi.fn()).textContent).toContain('not filtered for allergies or diets')
  })

  it('is dismissed through the remembered skip', () => {
    const skip = vi.fn()
    press(render(skip), 'Not now')
    expect(skip).toHaveBeenCalledTimes(1)
  })

  it('opens the three steps in place', () => {
    const page = render(vi.fn())
    press(page, 'Set up')
    expect(page.textContent).toContain('Step 1 of 3')
  })
})
