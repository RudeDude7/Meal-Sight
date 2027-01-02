import { amountText } from '@/lib/plurals'
import { useCallback, useEffect, useState } from 'react'

import { ApiError } from '@/api/client'
import {
  deletePantryItem,
  deletePantryItems,
  editPantryItem,
  getExpiringPantryItems,
  getPantry,
  addPantryItem,
} from '@/api/pantry'
import { logWaste } from '@/api/waste'
import { PageError } from '@/components/common/PageError'
import { PageLoading } from '@/components/common/PageLoading'
import { Button } from '@/components/primitives/Button'
import { EmptyState } from '@/components/primitives/EmptyState'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { AddPantryItemForm } from '@/components/pantry/AddPantryItemForm'
import { CurrentDateTime } from '@/components/pantry/CurrentDateTime'
import { GroceryCapture } from '@/components/pantry/GroceryCapture'
import { PantryItemRow } from '@/components/pantry/PantryItemRow'
import { RememberedCorrections } from '@/components/pantry/RememberedCorrections'
import { SizesNeeded } from '@/components/pantry/SizesNeeded'
import { WhatCanIMake } from '@/components/pantry/WhatCanIMake'
import { isExpired } from '@/lib/expiry'
import { planImpactOf } from '@/lib/planImpact'
import { foldForSearch } from '@/lib/foldAccents'
import { usePlanImpact } from '@/lib/usePlanImpact'
import { isStale } from '@/lib/pantryStatus'
import {
  itemLabel,
  type ExpiringItem,
  type PantryDeleteResult,
  type PantryEditChanges,
  type PantryEditResult,
  type PantryItem,
  type ConfirmItemInput,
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
      item.quantity === null
        ? ''
        : `, now ${item.quantity_text ?? amountText(item.quantity, item.unit)}`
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
  const [showAllExpired, setShowAllExpired] = useState(false)
  const [confirmingThrowAll, setConfirmingThrowAll] = useState(false)
  const [throwingAll, setThrowingAll] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [query, setQuery] = useState('')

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
    const notes = result.notes ?? []
    setNotice(
      message || notes.length > 0
        ? { tone: 'info', text: message ?? notes[0]!, lines: message ? notes : notes.slice(1) }
        : null,
    )
    await load()
  }

  // Which days of the plan(s) held in this browser use an item is said INSIDE the confirm for removing it, before
  // the decision (the row's, the bulk one, "Throw out all"). It never stops the removal: the user may delete their
  // own food.
  const planImpactFor = useCallback(
    (item: PantryItem) => planImpactOf([item.id], itemLabel(item)),
    [],
  )

  async function handleRemove(item: PantryItem): Promise<void> {
    await deletePantryItem(item.id)
    setNotice(null)
    await load()
  }

  /**
   * Logs one item as expired waste and removes it, through the existing log_waste tool: the full quantity,
   * the same way Remove treats a delete as "all of it". Returns log_waste's own insight text, if any.
   */
  async function throwOut(item: PantryItem): Promise<string | null> {
    const result = await logWaste({
      item_name: item.name,
      quantity_wasted: item.quantity ?? 0,
      unit: item.unit,
      reason: 'expired',
    })
    // A row with no quantity has nothing to deduct, so the waste log leaves it in place: remove it by id.
    if (!result.removal.deleted) await deletePantryItems([item.id])
    return result.insight
  }

  async function handleWasteItem(item: PantryItem): Promise<void> {
    const insight = await throwOut(item)
    setWasteInsight(insight)
    setNotice({
      tone: 'info',
      text: `Threw out ${itemLabel(item)} and logged it as wasted (expired).`,
    })
    await load()
  }

  async function handleThrowOutAll(): Promise<void> {
    setThrowingAll(true)
    setNotice(null)
    const failed: string[] = []
    let insight: string | null = null
    for (const item of expiredItems) {
      try {
        insight = (await throwOut(item)) ?? insight
      } catch {
        failed.push(itemLabel(item))
      }
    }
    setWasteInsight(insight)
    const done = expiredItems.length - failed.length
    setNotice(
      failed.length === 0
        ? {
            tone: 'info',
            text: `Threw out ${done} expired ${done === 1 ? 'item' : 'items'} and logged them as wasted.`,
          }
        : {
            tone: 'negative',
            text: `Threw out ${done} of ${expiredItems.length} expired items. These could not be thrown out and are still here:`,
            lines: failed,
          },
    )
    setConfirmingThrowAll(false)
    setThrowingAll(false)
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
    setSelected(all ? new Set(shownItems.map((item) => item.id)) : new Set())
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

  async function handleAdd(item: ConfirmItemInput): Promise<void> {
    await addPantryItem(item)
    await load()
  }

  // The plan impact of a confirm, asked while that confirm is open (hooks first: before any early return).
  const selectedIds = [...selected]
  const onlySelected =
    selectedIds.length === 1 ? items?.find((i) => i.id === selectedIds[0]) : undefined
  const bulkImpact = usePlanImpact(
    confirmingBulk,
    selectedIds,
    onlySelected ? itemLabel(onlySelected) : 'what you removed',
  )
  const throwAllImpact = usePlanImpact(
    confirmingThrowAll,
    (items ?? []).filter(isExpired).map((item) => item.id),
    'what you would throw out',
  )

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

  const allSorted = [...(items ?? [])].sort((a, b) => {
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

  // Expired items get their own panel above the list, most overdue first, and are not mixed into it: a pantry
  // with many of them would be unreadable otherwise, but a panel (with a count in the header) is above the
  // fold, so they are not hidden either.
  const expiredItems = allSorted
    .filter(isExpired)
    .sort((a, b) => (a.days_remaining ?? 0) - (b.days_remaining ?? 0))
  const sortedItems = allSorted.filter((item) => !isExpired(item))
  const EXPIRED_PREVIEW = 5
  // The search box narrows both lists as you type, on the name as shown, the stored name and the category.
  // Accents are folded on both sides (as the match key folds them), so "jalapeno" finds "jalapeño": most keyboards
  // cannot type the accent.
  const needle = foldForSearch(query.trim())
  const matches = (item: PantryItem): boolean =>
    needle === '' ||
    [itemLabel(item), item.name, item.category].some((text) => foldForSearch(text).includes(needle))
  const shownItems = sortedItems.filter(matches)
  const shownExpired = expiredItems.filter(matches)
  const visibleExpired = showAllExpired ? shownExpired : shownExpired.slice(0, EXPIRED_PREVIEW)

  const allSelected = shownItems.length > 0 && shownItems.every((item) => selected.has(item.id))
  const someSelected = selected.size > 0 && !allSelected
  const selectedNames = sortedItems.filter((item) => selected.has(item.id)).map(itemLabel)

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-title text-ink-900">Pantry</h1>
        <CurrentDateTime onDayChange={() => void load()} />
      </div>

      <div className="mt-6">
        <GroceryCapture
          onConfirmed={(summary) => {
            setNotice({ tone: summary.tone, text: summary.text, lines: summary.lines })
            void load()
          }}
        />
      </div>

      <div className="mt-6" data-testid="add-item-section">
        <AddPantryItemForm onAdd={handleAdd} />
      </div>

      <div className="mt-6">
        <SizesNeeded onSaved={() => void load()} />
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

      {sortedItems.length + expiredItems.length > 0 && (
        <div className="mt-6 flex flex-wrap items-end gap-3" data-testid="pantry-search">
          <label className="flex min-w-0 basis-full flex-col gap-1 sm:flex-1 sm:basis-0">
            <span className="text-label text-ink-600">Search your pantry</span>
            <input
              type="search"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value)
                setSelected(new Set()) // a selection the page no longer shows must not be removable
                setConfirmingBulk(false)
              }}
              placeholder="Name or category, e.g. tomato or dairy"
              className="w-full rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900"
            />
          </label>
          {needle !== '' && (
            <div className="flex items-center gap-3 pb-2">
              <span className="text-label text-ink-600" data-testid="pantry-search-count">
                {`${shownItems.length + shownExpired.length} of ${sortedItems.length + expiredItems.length} shown`}
              </span>
              <Button variant="ghost" onClick={() => setQuery('')}>
                Clear
              </Button>
            </div>
          )}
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

      {expiredItems.length > 0 && (
        <div className="mt-6" data-testid="expired-panel">
          <Ticket padding="compact" className="border-signal-negative">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-2">
                  <h2 className="text-heading text-ink-900">Expired</h2>
                  <Stamp signal="negative">{`${expiredItems.length} ${expiredItems.length === 1 ? 'item' : 'items'}`}</Stamp>
                </div>
                <p className="text-label text-ink-600">
                  Past the date on the pack or the estimated shelf life. Throwing one out logs it as
                  waste and removes it. If an estimate is wrong, edit the item and enter the pack's
                  date.
                </p>
              </div>
              {!confirmingThrowAll ? (
                <Button
                  variant="secondary"
                  className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                  onClick={() => setConfirmingThrowAll(true)}
                  disabled={expiredItems.length < 2}
                >
                  {`Throw out all ${expiredItems.length}`}
                </Button>
              ) : (
                <div className="flex flex-col items-end gap-1">
                  <div className="flex items-center gap-2">
                    <span className="text-label text-ink-600">
                      {`Log all ${expiredItems.length} as wasted and remove them?`}
                    </span>
                    <Button
                      variant="secondary"
                      className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                      onClick={() => void handleThrowOutAll()}
                      disabled={throwingAll || throwAllImpact.checking}
                    >
                      {throwingAll ? 'Throwing out…' : `Yes, throw out ${expiredItems.length}`}
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => setConfirmingThrowAll(false)}
                      disabled={throwingAll}
                    >
                      Cancel
                    </Button>
                  </div>
                  {throwAllImpact.checking && (
                    <p className="text-label text-steel-400">Checking your plan…</p>
                  )}
                  {throwAllImpact.lines.map((line) => (
                    <p key={line} className="text-label text-ink-900" data-testid="plan-impact">
                      {line}
                    </p>
                  ))}
                </div>
              )}
            </div>

            <div className="mt-4 flex flex-col gap-3">
              {visibleExpired.map((item) => (
                <PantryItemRow
                  key={item.id}
                  item={item}
                  expiring={expiringByName.get(canonicalKey(item.name))}
                  onEdit={handleEdit}
                  onRemove={handleRemove}
                  onWaste={handleWasteItem}
                  planImpactFor={planImpactFor}
                />
              ))}
            </div>
            {shownExpired.length === 0 && needle !== '' && (
              <p className="mt-3 text-label text-ink-600">
                No expired item matches “{query.trim()}”.
              </p>
            )}
            {shownExpired.length > EXPIRED_PREVIEW && (
              <div className="mt-3">
                <Button variant="ghost" onClick={() => setShowAllExpired((current) => !current)}>
                  {showAllExpired ? 'Show fewer' : `Show all ${shownExpired.length} expired items`}
                </Button>
              </div>
            )}
          </Ticket>
        </div>
      )}

      {sortedItems.length === 0 && expiredItems.length > 0 && (
        <p className="mt-6 text-body-lg text-ink-600">Nothing else is in your pantry right now.</p>
      )}

      {needle !== '' && shownItems.length === 0 && shownExpired.length === 0 && (
        <p className="mt-6 text-body-lg text-ink-600" data-testid="pantry-no-match">
          {`Nothing in your pantry matches “${query.trim()}”.`}
        </p>
      )}

      {sortedItems.length === 0 && expiredItems.length === 0 ? (
        <div className="mt-6">
          <EmptyState
            illustration="fridge"
            message="Your pantry is empty. Add a photo of your fridge or shelves to get started."
          />
        </div>
      ) : sortedItems.length > 0 ? (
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
                  ? `Select all ${shownItems.length}`
                  : `${selected.size} of ${shownItems.length} selected`}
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
                    {bulkImpact.checking && (
                      <p className="text-label text-steel-400">Checking your plan…</p>
                    )}
                    {bulkImpact.lines.map((line) => (
                      <p key={line} className="text-label text-ink-900" data-testid="plan-impact">
                        {line}
                      </p>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="secondary"
                      className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                      onClick={() => void handleBulkDelete()}
                      disabled={bulkDeleting || bulkImpact.checking}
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
            {shownItems.map((item) => (
              <PantryItemRow
                key={item.id}
                item={item}
                expiring={expiringByName.get(canonicalKey(item.name))}
                selected={selected.has(item.id)}
                onSelectedChange={handleSelectedChange}
                onEdit={handleEdit}
                onRemove={handleRemove}
                onWaste={handleWasteItem}
                planImpactFor={planImpactFor}
              />
            ))}
          </div>
        </>
      ) : null}

      <div className="mt-8">
        <RememberedCorrections refreshKey={items} />
      </div>

      <div className="mt-8">
        <WhatCanIMake pantryItemNames={(items ?? []).map((item) => item.name)} />
      </div>
    </section>
  )
}
