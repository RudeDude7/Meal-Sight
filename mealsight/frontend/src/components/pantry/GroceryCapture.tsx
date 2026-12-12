import { useState } from 'react'

import { ApiError } from '@/api/client'
import { confirmGroceries, scanGroceries } from '@/api/pantry'
import { PageLoading } from '@/components/common/PageLoading'
import { CaptureItemForm } from '@/components/pantry/CaptureItemForm'
import { PhotoInput } from '@/components/recommend/PhotoInput'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import {
  applyOutcomes,
  blankForm,
  describeConfirm,
  formsFromScan,
  toConfirmItem,
  validateForm,
  withName,
  type CaptureForm,
} from '@/lib/groceryCapture'
import type { GroceryScan } from '@/types/pantry'

export interface CaptureSummary {
  tone: 'info' | 'negative'
  text: string
  lines: string[]
}

interface GroceryCaptureProps {
  /** Called after every confirmation that wrote something, so the page can show what happened and reload. */
  onConfirmed: (summary: CaptureSummary) => void
}

type Stage = 'closed' | 'photo' | 'reading' | 'review'

const items = (n: number): string => `${n} ${n === 1 ? 'item' : 'items'}`

/**
 * The deliberate way to add groceries: photograph them, review what vision proposes, correct it, and confirm.
 * Nothing is written until the user confirms. The Home page reads a photo and merges it into the pantry at once,
 * which suits "what can I cook right now"; vision is wrong about half the time, so after a shopping trip this
 * asks first. Items are photographed best one at a time, and the page says so without nagging.
 */
export function GroceryCapture({ onConfirmed }: GroceryCaptureProps) {
  const [stage, setStage] = useState<Stage>('closed')
  const [photo, setPhoto] = useState<File | null>(null)
  const [scan, setScan] = useState<GroceryScan | null>(null)
  const [scanId, setScanId] = useState<string | null>(null)
  const [forms, setForms] = useState<CaptureForm[]>([])
  const [error, setError] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(null)
  const [confirming, setConfirming] = useState(false)

  function reset(): void {
    setStage('closed')
    setPhoto(null)
    setScan(null)
    setScanId(null)
    setForms([])
    setError(null)
    setBanner(null)
  }

  async function handleRead(): Promise<void> {
    if (!photo) return
    setError(null)
    setStage('reading')
    try {
      const result = await scanGroceries(photo)
      setScan(result)
      setScanId(result.scan_id)
      setForms(formsFromScan(result))
      setStage('review')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not read that photo.')
      setStage('photo')
    }
  }

  function patchForm(key: string, patch: Partial<CaptureForm>): void {
    setForms((current) =>
      current.map((form) => {
        if (form.key !== key) return form
        const { name, ...rest } = patch
        const renamed = name === undefined ? form : withName(form, name)
        return { ...renamed, ...rest, error: null }
      }),
    )
  }

  async function handleConfirm(): Promise<void> {
    if (scanId === null || forms.length === 0) return
    const problems = forms.map((form) => validateForm(form))
    if (problems.some((problem) => problem !== null)) {
      setForms((current) =>
        current.map((form, index) => ({ ...form, error: problems[index] ?? null })),
      )
      setBanner('Fix the items marked below, then confirm.')
      return
    }
    setConfirming(true)
    setBanner(null)
    try {
      const result = await confirmGroceries(scanId, forms.map(toConfirmItem))
      const summary = describeConfirm(result)
      const remaining = applyOutcomes(forms, result.outcomes)
      onConfirmed({ tone: result.failed_count > 0 ? 'negative' : 'info', ...summary })
      if (remaining.length === 0) {
        reset()
      } else {
        setForms(remaining)
        setScanId(result.next_scan_id ?? scanId)
        setBanner(`${summary.text} ${items(remaining.length)} still need attention, shown below.`)
      }
    } catch (err) {
      setBanner(err instanceof ApiError ? err.message : 'Could not add these items.')
    } finally {
      setConfirming(false)
    }
  }

  if (stage === 'closed') {
    return (
      <Ticket padding="compact">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h2 className="text-heading text-ink-900">Add groceries from a photo</h2>
            <p className="text-label text-ink-600">
              Photograph what you bought, check what was found, then confirm. Nothing is saved until
              you do.
            </p>
          </div>
          <Button variant="secondary" onClick={() => setStage('photo')}>
            Photograph groceries
          </Button>
        </div>
      </Ticket>
    )
  }

  if (stage === 'photo' || stage === 'reading') {
    return (
      <Ticket padding="compact">
        <h2 className="text-heading text-ink-900">Add groceries from a photo</h2>
        <p className="mt-1 text-label text-ink-600">
          Tip: photograph items one at a time. A single clear item is read far more accurately than
          a full shelf.
        </p>
        <div className="mt-4">
          <PhotoInput file={photo} onChange={setPhoto} disabled={stage === 'reading'} />
        </div>
        {stage === 'reading' && (
          <div className="mt-4">
            <PageLoading label="Reading your photo…" />
          </div>
        )}
        {error && <p className="mt-3 text-label text-signal-negative">{error}</p>}
        <div className="mt-4 flex items-center gap-2">
          <Button
            variant="primary"
            onClick={() => void handleRead()}
            disabled={!photo || stage === 'reading'}
          >
            {stage === 'reading' ? 'Reading…' : 'Read photo'}
          </Button>
          <Button variant="ghost" onClick={reset} disabled={stage === 'reading'}>
            Cancel
          </Button>
        </div>
      </Ticket>
    )
  }

  const count = forms.length
  const actionBar = (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        variant="primary"
        onClick={() => void handleConfirm()}
        disabled={confirming || count === 0}
      >
        {confirming ? 'Adding…' : count === 0 ? 'Add to pantry' : `Add ${items(count)} to pantry`}
      </Button>
      <Button
        variant="secondary"
        onClick={() => setForms((c) => [...c, blankForm()])}
        disabled={confirming}
      >
        Add an item vision missed
      </Button>
      <Button variant="ghost" onClick={reset} disabled={confirming}>
        Discard
      </Button>
    </div>
  )

  return (
    <Ticket padding="compact">
      <h2 className="text-heading text-ink-900">Check what was found</h2>
      {scan !== null && scan.vision_failed ? (
        <p className="mt-1 text-body-lg text-signal-negative" data-testid="capture-message">
          The photo reader isn’t available right now, so nothing was found. Try again in a moment,
          or add what you bought by hand.
        </p>
      ) : scan !== null && scan.identified_count === 0 && count === 0 ? (
        <p className="mt-1 text-body-lg text-ink-900" data-testid="capture-message">
          I couldn’t find any items in that photo. A closer, well-lit photo of one item works best.
          You can also add what you bought by hand.
        </p>
      ) : (
        <p className="mt-1 text-label text-ink-600">
          {scan !== null && scan.identified_count > 0
            ? `Vision found ${items(scan.identified_count)}. `
            : ''}
          Correct anything that’s wrong, remove what isn’t there, and add what it missed. Nothing is
          saved until you confirm.
        </p>
      )}
      {scan?.crowded && (
        <p className="mt-2 text-label text-steel-400" data-testid="crowded-note">
          That’s a lot for one photo, so expect more mistakes. Items photographed one at a time are
          read more accurately.
        </p>
      )}
      {banner && <p className="mt-3 text-label text-signal-negative">{banner}</p>}

      {count >= 5 && <div className="mt-4">{actionBar}</div>}
      <div className="mt-4 flex flex-col gap-3">
        {forms.map((form) => (
          <CaptureItemForm
            key={form.key}
            form={form}
            disabled={confirming}
            onChange={(patch) => patchForm(form.key, patch)}
            onRemove={() => setForms((current) => current.filter((f) => f.key !== form.key))}
          />
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {actionBar}
        {scan !== null && (scan.vision_failed || scan.identified_count === 0) && (
          <Button variant="ghost" onClick={() => setStage('photo')} disabled={confirming}>
            Try another photo
          </Button>
        )}
      </div>
    </Ticket>
  )
}
