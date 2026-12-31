import { amountText } from '@/lib/plurals'
import { useCallback, useEffect, useRef, useState } from 'react'

import { ApiError } from '@/api/client'
import { editPantryItem, getSizesNeeded } from '@/api/pantry'
import { AmountFields } from '@/components/pantry/AmountFields'
import { Button } from '@/components/primitives/Button'
import { Ticket } from '@/components/primitives/Ticket'
import { Well } from '@/components/primitives/Well'
import { amountError, amountFields, type AmountDraft } from '@/lib/packageAmount'
import type { SizeNeed } from '@/types/pantry'

const recipesText = (n: number): string => `used by ${n} ${n === 1 ? 'recipe' : 'recipes'}`

/**
 * Cooking takes an amount off a row only when it knows how much is in each container. This says how many rows are
 * missing that, and lets the size be set for each without hunting: an inline list (not a dialog), most-used first,
 * each row saying how many recipes it affects so the top few can be done and the rest left. Nothing is guessed:
 * every size starts blank. Enter saves and moves to the next; Skip hides a row until the page is reloaded.
 */
export function SizesNeeded({ onSaved }: { onSaved: () => void }) {
  const [needs, setNeeds] = useState<SizeNeed[] | null>(null)
  const [open, setOpen] = useState(false)
  const [skipped, setSkipped] = useState<Set<number>>(new Set())
  const [showSkipped, setShowSkipped] = useState(false)
  const [drafts, setDrafts] = useState<Record<number, AmountDraft>>({})
  const [errors, setErrors] = useState<Record<number, string>>({})
  const [saving, setSaving] = useState<number | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const refocus = useRef(false)

  const load = useCallback(async () => {
    try {
      setNeeds((await getSizesNeeded()).items)
    } catch {
      setNeeds([]) // this is an offer, not the page: if it cannot be worked out there is nothing to show
    }
  }, [])
  useEffect(() => {
    void load()
  }, [load])

  const visible = (needs ?? []).filter((n) => showSkipped || !skipped.has(n.id))
  // After a save or a skip the next row's size field takes the focus, so the keyboard can run down the list.
  useEffect(() => {
    if (!refocus.current) return
    refocus.current = false
    listRef.current?.querySelector<HTMLInputElement>('input[type="number"]')?.focus()
  }, [needs, skipped])

  if (needs === null || needs.length === 0) return null

  const draftOf = (n: SizeNeed): AmountDraft => drafts[n.id] ?? { size: '', unit: n.size_unit }

  async function save(n: SizeNeed): Promise<void> {
    const draft = draftOf(n)
    const problem = amountError(draft)
    if (draft.size.trim() === '' || problem !== null) {
      setErrors((e) => ({ ...e, [n.id]: problem ?? 'Enter how much is in each one, or Skip.' }))
      return
    }
    setErrors((e) => ({ ...e, [n.id]: '' }))
    setSaving(n.id)
    try {
      await editPantryItem(n.id, amountFields(draft))
      refocus.current = true
      await load()
      onSaved()
    } catch (err) {
      const gone = err instanceof ApiError && err.status === 404
      setErrors((e) => ({
        ...e,
        [n.id]: gone
          ? 'That item is no longer in your pantry.'
          : err instanceof ApiError
            ? err.message
            : 'Could not save that size.',
      }))
      // Deleted while the list was open: the row is out of date, so the list is read again.
      if (gone) void load()
    } finally {
      setSaving(null)
    }
  }

  return (
    <div data-testid="sizes-needed">
      <Ticket padding="compact" className="border-signal-info">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-body-lg text-ink-900" data-testid="sizes-needed-strip">
            {needs.length} {needs.length === 1 ? 'item needs' : 'items need'} a size before cooking
            can use {needs.length === 1 ? 'it' : 'them'}.
          </p>
          <Button variant="secondary" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? 'Hide sizes' : 'Set sizes'}
          </Button>
        </div>
        {open && (
          <div className="mt-3 flex flex-col gap-3" ref={listRef} data-testid="sizes-list">
            <p className="text-label text-ink-700">
              How much is in one bag, bottle or jar, from its label. Listed by how many recipes each
              one affects, so the first few are most of the benefit.
            </p>
            {visible.map((n) => (
              <form
                key={n.id}
                data-testid="size-row"
                onSubmit={(event) => {
                  event.preventDefault()
                  void save(n)
                }}
              >
                <Well className="flex flex-col gap-2 p-3">
                  <p className="text-body-lg text-ink-900">
                    <span className="font-medium">{n.name}</span> ·{' '}
                    {n.quantity_text ?? amountText(n.quantity, n.unit)} ·{' '}
                    <span className="text-ink-600" data-testid="recipes-affected">
                      {recipesText(n.recipes_affected)}
                    </span>
                  </p>
                  <div className="flex flex-wrap items-end gap-2">
                    <AmountFields
                      draft={draftOf(n)}
                      onChange={(d) => setDrafts((all) => ({ ...all, [n.id]: d }))}
                      disabled={saving === n.id}
                      label={n.name}
                      heading={`Amount in each${n.unit ? ` ${n.unit}` : ''}`}
                      kinds={n.size_units}
                    />
                    <Button variant="secondary" type="submit" disabled={saving === n.id}>
                      Save
                    </Button>
                    <Button
                      variant="ghost"
                      disabled={saving === n.id}
                      onClick={() => {
                        refocus.current = true
                        setSkipped((s) => new Set(s).add(n.id))
                      }}
                    >
                      Skip
                    </Button>
                  </div>
                  {errors[n.id] && (
                    <p className="text-label text-signal-negative">{errors[n.id]}</p>
                  )}
                </Well>
              </form>
            ))}
            {skipped.size > 0 && (
              <Button variant="ghost" onClick={() => setShowSkipped((s) => !s)}>
                {showSkipped ? 'Hide skipped' : `Show ${skipped.size} skipped`}
              </Button>
            )}
          </div>
        )}
      </Ticket>
    </div>
  )
}
