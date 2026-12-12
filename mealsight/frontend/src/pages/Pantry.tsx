import { useCallback, useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import {
  deletePantryItem,
  deletePantryItems,
  editPantryItem,
  getExpiringPantryItems,
  getPantry,
  updatePantry,
} from '@/api/pantry'
import { logWaste } from '@/api/waste'
import { PageError } from '@/components/common/PageError'
import { PageLoading } from '@/components/common/PageLoading'
import { Button } from '@/components/primitives/Button'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Ticket } from '@/components/primitives/Ticket'
import { AddPantryItemForm } from '@/components/pantry/AddPantryItemForm'
import { CurrentDateTime } from '@/components/pantry/CurrentDateTime'
import { PantryItemRow } from '@/components/pantry/PantryItemRow'
import { WhatCanIMake } from '@/components/pantry/WhatCanIMake'
import { isStale } from '@/lib/pantryStatus'
import type {
  ExpiringItem,
  PantryDeleteResult,
  PantryEditChanges,
  PantryEditResult,
  PantryItem,
  PantryItemInput,
} from '@/types/pantry'

interface Notice {
  tone: 'info' | 'negative'
  text: string
  /** One line per row that needs attention. */
  lines?: string[]
}

/** What a rename did, in words: the typed name is not always the stored one, and a merge changes the count. */
function describeEdit(result: PantryEditResult): string | null {
  const { previous_name: previous, name, typed_name: typed, item } = result
  if (result.action === 'merged') {
    const amount =
      item.quantity === null ? '' : `, now ${item.quantity}${item.unit ? ` ${item.unit}` : ''}`
    return `“${previous}” was merged into the existing “${name}”${amount}. Its category and shelf life follow “${name}”.`
  }
  if (previous !== name) {
    const saved =
      typed !== null && typed.trim().toLowerCase() !== name ? ` (saved as “${name}”)` : ''
    return `“${previous}” is now “${name}”${saved}: category ${item.category}${
      item.days_remaining !== null ? `, ${item.days_remaining} days left` : ''
    }. Matching and shelf life use the new name.`
  }
  return null
}

/** The outcome of a bulk delete, honest about every row that was not deleted. */
function describeBulkDelete(result: PantryDeleteResult, requested: number): Notice {
  const lines = result.outcomes
    .filter((o) => o.status !== 'deleted')
    .map((o) =>
      o.status === 'not_found'
        ? `Item ${o.id} was already gone.`
        : `${o.name ?? `Item ${o.id}`} could not be removed: ${o.error ?? 'unknown error'}.`,
    )
  if (result.failed_count === 0 && result.not_found_count === 0) {
    return {
      tone: 'info',
      text: `Removed ${result.deleted_count} ${result.deleted_count === 1 ? 'item' : 'items'}.`,
    }
  }
  const failedNote =
    result.failed_count > 0 ? ' The ones that failed are still selected so you can try again.' : ''
  return {
    tone: result.failed_count > 0 ? 'negative' : 'info',
    text: `Removed ${result.deleted_count} of ${requested} items.${failedNote}`,
    lines,
  }
}

function canonicalKey(name: string): string {
  return name.trim().toLowerCase()
}

/** Expired and expiring both outrank a plain fresh item; stale is its own, lower-urgency tier. */
function sortPriority(expiring: ExpiringItem | undefined, stale: boolean): number {
  if (expiring && expiring.days_remaining < 0) return 0
  if (expiring) return 1
  if (stale) return 2
  return 3
}

export function Pantry() {
  const [items, setItems] = useState<PantryItem[] | null>(null)
  const [expiring, setExpiring] = useState<ExpiringItem[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  // Set only right after a "Throw out" action, from log_waste's own
  // real insight text (mealsight.pantry.waste) — never client-invented
  // copy. The row that triggered it is gone by the time this renders
  // (log_waste always removes the full quantity), so the insight has
  // to live at the page level to be visible at all.
  const [wasteInsight, setWasteInsight] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [confirmingBulk, setConfirmingBulk] = useState(false)
  const [bulkDeleting, setBulkDeleting] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const [pantryResponse, expiringResponse] = await Promise.all([
        getPantry(),
        getExpiringPantryItems(),
      ])
      setItems(pantryResponse.items)
      // A row that no longer exists cannot stay selected.
      setSelected((current) => {
        const present = new Set(pantryResponse.items.map((item) => item.id))
        const kept = [...current].filter((id) => present.has(id))
        return kept.length === current.size ? current : new Set(kept)
      })
      setExpiring(expiringResponse.items)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load your pantry.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function handleEdit(item: PantryItem, changes: PantryEditChanges): Promise<void> {
    // PATCH /api/pantry/{id} SETS absolute values. (PATCH /api/pantry on the collection only ever adds, which
    // is right for photo sightings and wrong for an edit: sending "new minus what the page last saw" lands
    // wrong whenever the pantry changed since the page loaded.)
    const result = await editPantryItem(item.id, changes)
    const message = describeEdit(result)
    setNotice(message ? { tone: 'info', text: message } : null)
    await load()
  }

  async function handleRemove(item: PantryItem): Promise<void> {
    await deletePantryItem(item.id)
    setNotice(null)
    await load()
  }

  async function handleWasteItem(item: PantryItem): Promise<void> {
    // The full quantity, not a partial one: "throw out" on an expired
    // row means the whole thing is gone, the same way this page's own
    // Remove already treats a delete as "all of it" (deletePantryItem
    // resolves to remove_items with the item's full current quantity).
    const result = await logWaste({
      item_name: item.name,
      quantity_wasted: item.quantity ?? 0,
      unit: item.unit,
      reason: 'expired',
    })
    setWasteInsight(result.insight)
    // A row with no quantity has nothing to deduct, so the waste log leaves it in place: remove it by id.
    if (!result.removal.deleted) await deletePantryItems([item.id])
    await load()
  }

  function handleSelectedChange(item: PantryItem, isSelected: boolean): void {
    setConfirmingBulk(false)
    setSelected((current) => {
      const next = new Set(current)
      if (isSelected) next.add(item.id)
      else next.delete(item.id)
      return next
    })
  }

  function handleSelectAll(all: boolean): void {
    setConfirmingBulk(false)
    setSelected(all ? new Set((items ?? []).map((item) => item.id)) : new Set())
  }

  async function handleBulkDelete(): Promise<void> {
    const ids = [...selected]
    setBulkDeleting(true)
    setNotice(null)
    try {
      const result = await deletePantryItems(ids)
      setNotice(describeBulkDelete(result, ids.length))
      // Rows that were deleted leave the selection; rows that failed stay in it, ready to retry.
      setSelected(new Set(result.outcomes.filter((o) => o.status === 'failed').map((o) => o.id)))
    } catch (err) {
      // The request itself failed, so what was deleted is unknown: reload and say so.
      setNotice({
        tone: 'negative',
        text: `${err instanceof ApiError ? err.message : 'The request failed.'} Some of the ${ids.length} selected items may not have been removed; the list below is what is actually in your pantry.`,
      })
    } finally {
      setConfirmingBulk(false)
      setBulkDeleting(false)
      await load()
    }
  }

  async function handleAdd(item: PantryItemInput): Promise<void> {
    await updatePantry([item])
    await load()
  }

  if (loading && items === null) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Pantry</h1>
        <div className="mt-6">
          <PageLoading label="Loading your pantry…" />
        </div>
      </section>
    )
  }

  if (error && items === null) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Pantry</h1>
        <div className="mt-6">
          <PageError message={error} onRetry={() => void load()} />
        </div>
      </section>
    )
  }

  const expiringByName = new Map(expiring.map((item) => [canonicalKey(item.name), item]))

  const sortedItems = [...(items ?? [])].sort((a, b) => {
    const aExpiring = expiringByName.get(canonicalKey(a.name))
    const bExpiring = expiringByName.get(canonicalKey(b.name))
    const aStale = !aExpiring && isStale(a.last_seen_date)
    const bStale = !bExpiring && isStale(b.last_seen_date)
    const aPriority = sortPriority(aExpiring, aStale)
    const bPriority = sortPriority(bExpiring, bStale)
    if (aPriority !== bPriority) return aPriority - bPriority
    const aDays = a.days_remaining ?? Number.POSITIVE_INFINITY
    const bDays = b.days_remaining ?? Number.POSITIVE_INFINITY
    if (aDays !== bDays) return aDays - bDays
    return a.name.localeCompare(b.name)
  })

  const allSelected = sortedItems.length > 0 && sortedItems.every((item) => selected.has(item.id))
  const someSelected = selected.size > 0 && !allSelected
  const selectedNames = sortedItems.filter((item) => selected.has(item.id)).map((item) => item.name)

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-title text-ink-900">Pantry</h1>
        <CurrentDateTime />
      </div>

      {notice && (
        <div className="mt-6">
          <Ticket
            padding="compact"
            className={notice.tone === 'negative' ? 'border-signal-negative' : 'border-signal-info'}
          >
            <div className="flex items-start justify-between gap-4">
              <div className="flex flex-col gap-1">
                <p
                  className={[
                    'text-body-lg',
                    notice.tone === 'negative' ? 'text-signal-negative' : 'text-ink-900',
                  ].join(' ')}
                >
                  {notice.text}
                </p>
                {notice.lines?.map((line) => (
                  <p key={line} className="font-mono text-label text-ink-600">
                    {line}
                  </p>
                ))}
              </div>
              <Button variant="ghost" onClick={() => setNotice(null)}>
                Dismiss
              </Button>
            </div>
          </Ticket>
        </div>
      )}

      {wasteInsight && (
        <div className="mt-6">
          <Ticket padding="compact" className="border-signal-info">
            <div className="flex items-start justify-between gap-4">
              <p className="text-body-lg text-ink-900">{wasteInsight}</p>
              <Button variant="ghost" onClick={() => setWasteInsight(null)}>
                Dismiss
              </Button>
            </div>
          </Ticket>
        </div>
      )}

      {sortedItems.length === 0 ? (
        <div className="mt-6">
          <EmptyState
            illustration="fridge"
            message="Your pantry is empty. Add a photo of your fridge or shelves to get started."
          />
        </div>
      ) : (
        <>
          <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-3 text-body-lg text-ink-900">
              <input
                type="checkbox"
                checked={allSelected}
                ref={(element) => {
                  if (element) element.indeterminate = someSelected
                }}
                onChange={(event) => handleSelectAll(event.target.checked)}
                disabled={bulkDeleting}
                className="h-4 w-4 accent-ink-900"
              />
              <span>
                {selected.size === 0
                  ? `Select all ${sortedItems.length}`
                  : `${selected.size} of ${sortedItems.length} selected`}
              </span>
            </label>

            {selected.size > 0 && !confirmingBulk && (
              <div className="flex items-center gap-2">
                <Button variant="ghost" onClick={() => handleSelectAll(false)}>
                  Clear selection
                </Button>
                <Button
                  variant="secondary"
                  className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                  onClick={() => setConfirmingBulk(true)}
                >
                  {`Remove ${selected.size} selected`}
                </Button>
              </div>
            )}
          </div>

          {confirmingBulk && (
            <div className="mt-3">
              <Ticket padding="compact" className="border-signal-negative">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-col gap-1">
                    <p className="text-body-lg text-ink-900">
                      {`Remove ${selected.size} ${selected.size === 1 ? 'item' : 'items'} from your pantry? This can't be undone.`}
                    </p>
                    <p className="text-label capitalize text-ink-600">
                      {selectedNames.slice(0, 6).join(', ')}
                      {selectedNames.length > 6 ? `, and ${selectedNames.length - 6} more` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="secondary"
                      className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                      onClick={() => void handleBulkDelete()}
                      disabled={bulkDeleting}
                    >
                      {bulkDeleting
                        ? 'Removing…'
                        : `Yes, remove ${selected.size} ${selected.size === 1 ? 'item' : 'items'}`}
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => setConfirmingBulk(false)}
                      disabled={bulkDeleting}
                    >
                      Cancel
                    </Button>
                  </div>
                </div>
              </Ticket>
            </div>
          )}

          <div className="mt-3 flex flex-col gap-3">
            {sortedItems.map((item) => (
              <PantryItemRow
                key={item.id}
                item={item}
                expiring={expiringByName.get(canonicalKey(item.name))}
                selected={selected.has(item.id)}
                onSelectedChange={handleSelectedChange}
                onEdit={handleEdit}
                onRemove={handleRemove}
                onWaste={handleWasteItem}
              />
            ))}
          </div>
        </>
      )}

      <div className="mt-8">
        <AddPantryItemForm onAdd={handleAdd} />
      </div>

      <div className="mt-8">
        <WhatCanIMake pantryItemNames={(items ?? []).map((item) => item.name)} />
      </div>
    </section>
  )
}
