import { act } from 'react'
import { createRoot } from 'react-dom/client'
import type { Root } from 'react-dom/client'
import { beforeEach, describe, expect, it } from 'vitest'

import { EMPTY_PROFILE, PROFILE_STORAGE_KEY } from '@/lib/browserProfile'
import { BrowserProfileProvider } from '@/lib/browserProfileProvider'
import { useBrowserProfile } from '@/lib/browserProfileContext'
import type { BrowserProfileApi } from '@/lib/browserProfileContext'

// IS_REACT_ACT_ENVIRONMENT lets act() flush state updates in this DOM-less-of-testing-library setup.
;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let api: BrowserProfileApi
function Probe() {
  api = useBrowserProfile()
  return <p>{api.onboarding === 'unseen' ? 'ONBOARDING' : 'APP'}</p>
}

let root: Root
let container: HTMLElement
function mount(): void {
  container = document.createElement('div')
  root = createRoot(container)
  act(() => {
    root.render(
      <BrowserProfileProvider>
        <Probe />
      </BrowserProfileProvider>,
    )
  })
}
function unmount(): void {
  act(() => root.unmount())
}

beforeEach(() => localStorage.clear())

describe('the first-visit flow', () => {
  it('shows on a first visit, and not again for a returning browser (saved)', () => {
    mount()
    expect(container.textContent).toBe('ONBOARDING')
    act(() => api.save({ ...EMPTY_PROFILE, dietary_restrictions: ['vegetarian'] }))
    expect(container.textContent).toBe('APP')
    unmount()

    mount() // a later visit from the same browser
    expect(container.textContent).toBe('APP')
    expect(api.profile.dietary_restrictions).toEqual(['vegetarian'])
    unmount()
  })

  it('is also not shown again after being skipped, and skipping stores no profile', () => {
    mount()
    act(() => api.skip())
    expect(localStorage.getItem(PROFILE_STORAGE_KEY)).toBeNull()
    unmount()

    mount()
    expect(container.textContent).toBe('APP')
    expect(api.profile).toEqual(EMPTY_PROFILE)
    unmount()
  })

  it('clearing the profile removes it and starts the flow over', () => {
    mount()
    act(() => api.save({ ...EMPTY_PROFILE, dietary_restrictions: ['vegan'] }))
    act(() => api.clear())
    expect(container.textContent).toBe('ONBOARDING')
    expect(api.profile).toEqual(EMPTY_PROFILE)
    expect(localStorage.getItem(PROFILE_STORAGE_KEY)).toBeNull()
    unmount()
  })
})
