import { isObject, readJson, removeKey, writeJson } from '@/lib/persist'
import { useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import { matchGroceryLines, markGroceryBought, type LineMatch } from '@/api/grocery'
import { confirmGroceries, scanGroceries } from '@/api/pantry'
import { PageLoading } from '@/components/common/PageLoading'
import { CaptureItemForm } from '@/components/pantry/CaptureItemForm'
import { PhotoInput } from '@/components/recommend/PhotoInput'
import { UploadPrivacyNote } from '@/components/recommend/UploadPrivacyNote'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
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
  /**
   * Set on the Grocery page: the shopping list the photographed items may also match. The review then SHOWS which
   * items match a line and ASKS whether to mark those lines bought. Nothing on the list changes unless ticked.
   */
  groceryListId?: number
}

type Stage = 'closed' | 'photo' | 'reading' | 'review'

const CAPTURE_KEY = 'mealsight.pantry.capture.v1'

interface KeptCapture {
  scan: GroceryScan | null
  scanId: string
  forms: CaptureForm[]
  banner: string | null
}

function checkKept(value: unknown): KeptCapture | null {
  if (!isObject(value) || typeof value.scanId !== 'string' || !Array.isArray(value.forms))
    return null
  if (value.forms.length === 0) return null
  return {
    scan: isObject(value.scan) ? (value.scan as unknown as GroceryScan) : null,
    scanId: value.scanId,
    forms: value.forms as CaptureForm[],
    banner: typeof value.banner === 'string' ? value.banner : null,
  }
}

const items = (n: number): string => `${n} ${n === 1 ? 'item' : 'items'}`

/**
 * The deliberate way to add groceries: photograph them, review what vision proposes, correct it, and confirm.
 * Nothing is written until the user confirms. The Home page reads a photo and merges it into the pantry at once,
 * which suits "what can I cook right now"; vision is wrong about half the time, so after a shopping trip this
 * asks first. Items are photographed best one at a time, and the page says so without nagging.
 */
export function GroceryCapture({ onConfirmed, groceryListId }: GroceryCaptureProps) {
  // What vision proposed is kept while it is being reviewed (this tab), so leaving the page mid-review does not
  // cost another photo read. The photo itself is not kept. The server may have forgotten the scan by the time the
  // user returns; confirming then says so, and nothing is added.
  const [kept] = useState(() => readJson(CAPTURE_KEY, 'session', checkKept))
  const [stage, setStage] = useState<Stage>(kept ? 'review' : 'closed')
  const [photo, setPhoto] = useState<File | null>(null)
  const [scan, setScan] = useState<GroceryScan | null>(kept?.scan ?? null)
  const [scanId, setScanId] = useState<string | null>(kept?.scanId ?? null)
  const [forms, setForms] = useState<CaptureForm[]>(kept?.forms ?? [])
  const [error, setError] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(kept?.banner ?? null)
  const [confirming, setConfirming] = useState(false)
  // Photographed items that also match a line of the shopping list (Grocery page only), and the lines the user has
  // chosen to mark bought. Nothing is ticked for them: a photo never clears a line by itself.
  const [matches, setMatches] = useState<LineMatch[]>([])
  const [tickedLines, setTickedLines] = useState<string[]>([])
  const nameKey = forms
    .map((f) => f.name.trim())
    .filter(Boolean)
    .join('\n')

  useEffect(() => {
    if (groceryListId === undefined || stage !== 'review' || nameKey === '') {
      setMatches([])
      return
    }
    let live = true
    const timer = setTimeout(() => {
      matchGroceryLines(groceryListId, nameKey.split('\n'))
        .then((found) => {
          if (!live) return
          const onList = found.filter((m) => m.line !== null)
          setMatches(onList)
          setTickedLines((current) => current.filter((l) => onList.some((m) => m.line === l)))
        })
        .catch(() => live && setMatches([]))
    }, 300)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [groceryListId, stage, nameKey])

  useEffect(() => {
    if (stage === 'review' && !confirming && scanId !== null)
      writeJson(CAPTURE_KEY, { scan, scanId, forms, banner }, 'session')
    else removeKey(CAPTURE_KEY, 'session')
  }, [stage, confirming, scan, scanId, forms, banner])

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
      // The user's answer to "mark these bought?", applied only to items that really went into the pantry. A line
      // nobody ticked is left exactly as it was.
      if (groceryListId !== undefined && matches.length > 0) {
        const written = new Set(
          forms.flatMap((form, index) =>
            result.outcomes[index]?.status !== 'failed' ? [form.name.trim().toLowerCase()] : [],
          ),
        )
        const lines = matches
          .filter(
            (m) =>
              m.line !== null && tickedLines.includes(m.line) && written.has(m.name.toLowerCase()),
          )
          .map((m) => m.line as string)
        if (lines.length > 0) {
          try {
            const marked = await markGroceryBought(groceryListId, lines)
            summary.lines = [
              ...summary.lines,
              `Marked bought on your shopping list: ${marked.bought.join(', ')}.`,
            ]
          } catch {
            summary.lines = [
              ...summary.lines,
              'The items are in your pantry, but your shopping list could not be updated. It is as it was.',
            ]
          }
        } else {
          summary.lines = [...summary.lines, 'Your shopping list was left as it was.']
        }
      }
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
        <div className="mt-4 flex flex-col gap-3">
          <UploadPrivacyNote photoOnly />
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
          The photo reader isn’t available, so nothing was found. Try again, or add items by hand.
        </p>
      ) : scan !== null && scan.identified_count === 0 && count === 0 ? (
        <p className="mt-1 text-body-lg text-ink-900" data-testid="capture-message">
          No items found in that photo. A closer, well-lit photo of one item works best, or add
          items by hand.
        </p>
      ) : (
        <p className="mt-1 text-label text-ink-600">
          {scan !== null && scan.identified_count > 0
            ? `Vision found ${items(scan.identified_count)}. `
            : ''}
          Fix, remove or add items. Nothing is saved until you confirm.
        </p>
      )}
      {scan?.crowded && (
        <p className="mt-2 text-label text-steel-400" data-testid="crowded-note">
          A lot for one photo, so expect mistakes. One item at a time is read more accurately.
        </p>
      )}
      {banner && <p className="mt-3 text-label text-signal-negative">{banner}</p>}

      {groceryListId !== undefined && matches.length > 0 && (
        <div className="mt-4" data-testid="mark-bought">
          <Well className="flex flex-col gap-2 p-4">
            <p className="text-body-lg text-ink-900">
              {matches.length === 1 ? 'One item is' : `${matches.length} items are`} also on your
              shopping list. Mark {matches.length === 1 ? 'it' : 'them'} bought?
            </p>
            <p className="text-label text-ink-600">
              Nothing on the list changes unless you tick it. Items that are not on the list just go
              to the pantry.
            </p>
            {matches.map((m) => (
              <label key={m.line} className="flex items-center gap-2 text-label text-ink-900">
                <input
                  type="checkbox"
                  checked={m.line !== null && tickedLines.includes(m.line)}
                  onChange={(event) =>
                    setTickedLines((current) =>
                      event.target.checked && m.line !== null
                        ? [...current, m.line]
                        : current.filter((l) => l !== m.line),
                    )
                  }
                  disabled={confirming}
                  aria-label={`Mark ${m.line} bought`}
                />
                {`Mark ${m.line} bought`}
                {m.quantity_text ? ` (the list has ${m.quantity_text})` : ''}
              </label>
            ))}
          </Well>
        </div>
      )}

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
