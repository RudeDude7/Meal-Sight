import { useCallback, useEffect, useState } from 'react'

import { getProfile } from '@/api/profile'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { CookingFields, CuisineFields, DietFields } from '@/components/profile/BrowserProfileFields'
import { CuisinePreferenceBars } from '@/components/profile/CuisinePreferenceBars'
import { TasteInsightsPanel } from '@/components/profile/TasteInsightsPanel'
import { PRIVACY_LINE, SHARED_DATA_LINE } from '@/lib/browserProfile'
import type { BrowserProfile } from '@/lib/browserProfile'
import { useBrowserProfile } from '@/lib/browserProfileContext'
import type { UserProfile } from '@/types/profile'

/**
 * Two different things live here, and the page says which is which. YOUR PREFERENCES are this browser's own
 * (localStorage), sent with each recommendation. The cuisine scores and taste insights below them are computed
 * on the server from the meals rated in this shared demo, so they are not private to the visitor.
 */
export function Profile() {
  const { profile: stored, save, clear } = useBrowserProfile()
  const [draft, setDraft] = useState<BrowserProfile>(stored)
  const [savedNote, setSavedNote] = useState(false)
  const dirty = JSON.stringify(draft) !== JSON.stringify(stored)

  // The server-side cuisine scores (shared). A failed load leaves the page usable: the preferences are local.
  const [serverProfile, setServerProfile] = useState<UserProfile | null>(null)
  const loadServer = useCallback(async () => {
    try {
      setServerProfile(await getProfile())
    } catch {
      setServerProfile(null)
    }
  }, [])
  useEffect(() => {
    void loadServer()
  }, [loadServer])

  // After "clear", the stored profile becomes empty: show the empty form too.
  useEffect(() => {
    setDraft(stored)
  }, [stored])

  const cuisineEntries = serverProfile ? Object.keys(serverProfile.cuisine_preferences) : []

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <h1 className="text-title text-ink-900">Profile</h1>

      <div className="mt-6 flex flex-col gap-8">
        <div>
          <h2 className="text-heading text-ink-900">Your preferences</h2>
          <Well className="mt-3 flex flex-col gap-1 p-3">
            <p className="text-label text-ink-600">{PRIVACY_LINE}</p>
            <p className="text-label text-ink-600">{SHARED_DATA_LINE}</p>
          </Well>
        </div>

        <DietFields value={draft} onChange={setDraft} />

        <div>
          <h3 className="text-heading text-ink-900">Cooking</h3>
          <div className="mt-3">
            <CookingFields value={draft} onChange={setDraft} />
          </div>
        </div>

        <CuisineFields value={draft} onChange={setDraft} />

        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="primary"
            disabled={!dirty}
            onClick={() => {
              save(draft)
              setSavedNote(true)
            }}
          >
            Save preferences
          </Button>
          <Button
            variant="secondary"
            onClick={() => {
              clear()
              setSavedNote(false)
            }}
          >
            Clear my preferences and start over
          </Button>
          {savedNote && !dirty && (
            <span role="status" className="text-label text-signal-positive">
              Saved in this browser.
            </span>
          )}
        </div>

        <div>
          <h3 className="text-heading text-ink-900">Cuisine scores from rated meals</h3>
          <p className="mt-1 text-label text-steel-400">
            Read-only, and shared: computed on the server from meals rated in this demo, by anyone.
            Cuisines you ticked above add a mild nudge on top of these for your requests only.
          </p>
          {cuisineEntries.length === 0 || !serverProfile ? (
            <div className="mt-3">
              <EmptyState
                illustration="spike"
                message="No rated meals yet — rate the meals you cook and this builds up automatically."
              />
            </div>
          ) : (
            <div className="mt-3">
              <CuisinePreferenceBars
                scores={serverProfile.cuisine_preferences}
                dataPoints={serverProfile.cuisine_preference_data_points}
              />
            </div>
          )}
        </div>

        <TasteInsightsPanel />
      </div>
    </section>
  )
}
