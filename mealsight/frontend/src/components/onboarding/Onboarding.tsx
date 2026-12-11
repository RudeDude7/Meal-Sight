import { useState } from 'react'

import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import { CookingFields, CuisineFields, DietFields } from '@/components/profile/BrowserProfileFields'
import { EMPTY_PROFILE, PRIVACY_LINE, SHARED_DATA_LINE } from '@/lib/browserProfile'
import type { BrowserProfile } from '@/lib/browserProfile'
import { useBrowserProfile } from '@/lib/browserProfileContext'

const STEPS = [
  { title: 'Food you avoid', hint: 'Restrictions and dislikes.' },
  { title: 'How you cook', hint: 'Household, time, protein.' },
  { title: 'What you like', hint: 'Favourite cuisines.' },
] as const

/**
 * First-visit setup: three short steps, every field optional, skippable at any step. It only collects what the
 * backend acts on. "Skip setup" leaves without saving anything and the flow is not shown again; "Save" stores
 * what was entered in this browser. Both mark the flow done.
 */
export function Onboarding() {
  const { save, skip } = useBrowserProfile()
  const [step, setStep] = useState(0)
  const [draft, setDraft] = useState<BrowserProfile>({ ...EMPTY_PROFILE })
  const last = step === STEPS.length - 1

  return (
    <Ticket>
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="font-mono text-label text-steel-400">
            Step {step + 1} of {STEPS.length}
          </p>
          <h1 className="text-title text-ink-900">Set up your tastes</h1>
          <p className="mt-1 text-body-lg text-ink-600">
            Optional, and it takes under a minute. Skip anything.
          </p>
        </div>
        <Button variant="ghost" onClick={skip}>
          Skip setup
        </Button>
      </div>

      <h2 className="mt-6 text-heading text-ink-900">{STEPS[step]?.title}</h2>
      <div className="mt-3">
        {step === 0 && <DietFields value={draft} onChange={setDraft} />}
        {step === 1 && <CookingFields value={draft} onChange={setDraft} />}
        {step === 2 && <CuisineFields value={draft} onChange={setDraft} />}
      </div>

      <Well className="mt-6 flex flex-col gap-1 p-3">
        <p className="text-label text-ink-600">{PRIVACY_LINE}</p>
        <p className="text-label text-ink-600">{SHARED_DATA_LINE}</p>
      </Well>

      <div className="mt-6 flex items-center justify-between gap-2">
        <Button variant="ghost" onClick={() => setStep(step - 1)} disabled={step === 0}>
          Back
        </Button>
        {last ? (
          <Button variant="primary" onClick={() => save(draft)}>
            Save and continue
          </Button>
        ) : (
          <Button variant="primary" onClick={() => setStep(step + 1)}>
            Next
          </Button>
        )}
      </div>
    </Ticket>
  )
}
