import { useCallback, useMemo, useState } from 'react'
import type { ReactNode } from 'react'

import {
  clearStoredProfile,
  EMPTY_PROFILE,
  loadOnboardingStatus,
  loadProfile,
  sanitizeProfile,
  saveOnboardingStatus,
  saveProfile,
} from '@/lib/browserProfile'
import type { BrowserProfile, OnboardingStatus } from '@/lib/browserProfile'
import { BrowserProfileContext } from '@/lib/browserProfileContext'

/** Holds the per-browser profile and whether the first-visit flow has been seen. Read once from localStorage. */
export function BrowserProfileProvider({ children }: { children: ReactNode }) {
  const [profile, setProfile] = useState<BrowserProfile>(() => loadProfile())
  const [onboarding, setOnboarding] = useState<OnboardingStatus>(() => loadOnboardingStatus())

  const save = useCallback((next: BrowserProfile) => {
    const clean = sanitizeProfile(next)
    saveProfile(clean)
    saveOnboardingStatus('done')
    setProfile(clean)
    setOnboarding('done')
  }, [])

  const skip = useCallback(() => {
    saveOnboardingStatus('done')
    setOnboarding('done')
  }, [])

  const clear = useCallback(() => {
    clearStoredProfile()
    setProfile({ ...EMPTY_PROFILE })
    setOnboarding('unseen')
  }, [])

  const value = useMemo(
    () => ({ profile, onboarding, save, skip, clear }),
    [profile, onboarding, save, skip, clear],
  )
  return <BrowserProfileContext.Provider value={value}>{children}</BrowserProfileContext.Provider>
}
