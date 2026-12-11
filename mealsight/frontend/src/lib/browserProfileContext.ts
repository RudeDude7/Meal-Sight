import { createContext, useContext } from 'react'

import type { BrowserProfile, OnboardingStatus } from '@/lib/browserProfile'
import { EMPTY_PROFILE } from '@/lib/browserProfile'

export interface BrowserProfileApi {
  profile: BrowserProfile
  onboarding: OnboardingStatus
  /** Saves the profile and marks onboarding done. */
  save: (profile: BrowserProfile) => void
  /** Leaves onboarding without saving anything. */
  skip: () => void
  /** Removes the stored profile and the onboarding mark: the flow shows again. */
  clear: () => void
}

// The default (no provider, e.g. in tests) has nothing stored and onboarding already done, so nothing changes.
export const BrowserProfileContext = createContext<BrowserProfileApi>({
  profile: EMPTY_PROFILE,
  onboarding: 'done',
  save: () => undefined,
  skip: () => undefined,
  clear: () => undefined,
})

export function useBrowserProfile(): BrowserProfileApi {
  return useContext(BrowserProfileContext)
}
