import { useState } from 'react'

import { Onboarding } from '@/components/onboarding/Onboarding'
import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { useBrowserProfile } from '@/lib/browserProfileContext'

/**
 * Setup, offered and not imposed: a card under the inputs, never a gate in front of them. It says what leaving it
 * costs. "Not now" is remembered (the same mark saving or skipping always set); the Profile page offers setup
 * again. "Set up" opens the same three steps, in place.
 */
export function SetupCard() {
  const { skip } = useBrowserProfile()
  const [open, setOpen] = useState(false)

  if (open) return <Onboarding />

  return (
    <Well className="flex flex-col gap-3 p-4">
      <div data-testid="setup-card">
        <h2 className="text-heading text-ink-900">
          Tell us what you avoid (optional, about a minute)
        </h2>
        <p className="mt-1 text-body-lg text-ink-600">
          Allergies, diets, dislikes, how you cook. Without it, recipes are not filtered for
          allergies or diets, and nothing is learned about your tastes until you cook. Anything you
          say in a request still applies.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => setOpen(true)}>
          Set up
        </Button>
        <Button variant="ghost" onClick={skip}>
          Not now
        </Button>
      </div>
    </Well>
  )
}
