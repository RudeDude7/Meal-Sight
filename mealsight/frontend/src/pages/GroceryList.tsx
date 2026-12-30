import { useCallback, useEffect, useRef, useState } from 'react'

import { loadStoredPlan } from '@/lib/planState'
import { shoppableSections } from '@/lib/assumedAvailable'
import { ApiError } from '@/api/client'
import { finishKept } from '@/api/kept'
import { getPantry } from '@/api/pantry'
import {
  addGroceryItem,
  dismissGrocerySuggestions,
  editGroceryItem,
  getGroceryList,
  getGrocerySuggestions,
  removeGroceryItems,
  restoreGroceryItems,
  setItemChecked,
  stockGroceryItems,
  type GroceryItemChanges,
} from '@/api/grocery'
import { PageError } from '@/components/common/PageError'
import { PageLoading } from '@/components/common/PageLoading'
import { Link } from 'react-router-dom'

import { EmptyState } from '@/components/primitives/EmptyState'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { AddGroceryItemForm } from '@/components/grocery/AddGroceryItemForm'
import { GroceryItemRow } from '@/components/grocery/GroceryItemRow'
import { GroceryCapture, type CaptureSummary } from '@/components/pantry/GroceryCapture'
import { GrocerySuggestions } from '@/components/grocery/GrocerySuggestions'
import { KeptCard } from '@/components/kept/KeptCard'
import { CookThis } from '@/components/recommend/result/CookThis'
import { Button } from '@/components/primitives/Button'
import { PLAN_SHARED_LINE } from '@/lib/browserProfile'
import { stockPlanFor, toConfirmItem, type StockDraft } from '@/lib/groceryStock'
import { groceryLineText } from '@/lib/groceryText'
import { findStaleList, updateStaleList, type StaleList } from '@/lib/groceryStale'
import { useDislikedNames } from '@/lib/useDislikedNames'
import { useKept } from '@/lib/useKept'
import { daysBetween, formatDay, todayIn } from '@/lib/planDates'
import { clientTimezone } from '@/lib/timezone'
import type { CookResponse } from '@/types/cook'
import type {
  GroceryList as GroceryListType,
  GroceryListItem,
  GrocerySuggestion,
  PantryItem,
} from '@/types/pantry'

/** How long an Undo stays available after a removal. */
export const UNDO_SECONDS = 15

interface Undo {
  label: string
  items: GroceryListItem[]
}

export function GroceryList() {
  const [list, setList] = useState<GroceryListType | null>(null)
  const [notFound, setNotFound] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [tickError, setTickError] = useState<string | null>(null)
  const [undo, setUndo] = useState<Undo | null>(null)
  const [confirmingClear, setConfirmingClear] = useState(false)
  const [busy, setBusy] = useState(false)
  const [suggestions, setSuggestions] = useState<GrocerySuggestion[]>([])
  const [pantry, setPantry] = useState<Map<string, PantryItem>>(new Map())
  const [confirmingStock, setConfirmingStock] = useState(false)
  const [stockMessage, setStockMessage] = useState<string | null>(null)
  // What a photographed batch did (Grocery page photo capture), shown beside the stock message.
  const [captureNotice, setCaptureNotice] = useState<CaptureSummary | null>(null)
  const kept = useKept()
  const [keptCooked, setKeptCooked] = useState<CookResponse | null>(null)
  const [keptDropNote, setKeptDropNote] = useState<string | null>(null)
  const undoTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // The pantry has moved since this plan's list was made: said here, where the list is read, and updated only when
  // the user says so.
  const [stale, setStale] = useState<StaleList | null>(null)
  const [updatingStale, setUpdatingStale] = useState(false)
  const [staleError, setStaleError] = useState<string | null>(null)

  /** Shows the Undo bar for UNDO_SECONDS. Only the latest removal can be undone: a new one replaces it. */
  function offerUndo(next: Undo): void {
    if (undoTimer.current) clearTimeout(undoTimer.current)
    setUndo(next)
    undoTimer.current = setTimeout(() => setUndo(null), UNDO_SECONDS * 1000)
  }
  useEffect(
    () => () => {
      if (undoTimer.current) clearTimeout(undoTimer.current)
    },
    [],
  )

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    setNotFound(false)
    try {
      const result = await getGroceryList()
      setList(result)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setNotFound(true)
      } else {
        setError(err instanceof ApiError ? err.message : 'Could not load your grocery list.')
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const planIdOfList = list?.plan?.plan_id
  useEffect(() => {
    if (!list || !planIdOfList) {
      setStale(null)
      return
    }
    let live = true
    void findStaleList(list).then((found) => {
      if (live) setStale(found)
    })
    return () => {
      live = false
    }
    // Re-check when the list itself is replaced (after an update), not on every tick.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list?.id, planIdOfList])

  async function handleUpdateStale(): Promise<void> {
    if (!stale || !list) return
    setUpdatingStale(true)
    setStaleError(null)
    try {
      const ticked = list.sections.flatMap((s) =>
        s.items.filter((i) => i.checked).map((i) => i.name),
      )
      setList(await updateStaleList(stale, ticked))
      setStale(null)
    } catch (err) {
      setStaleError(
        `The list could not be updated${err instanceof ApiError ? `: ${err.message}` : '.'}`,
      )
    } finally {
      setUpdatingStale(false)
    }
  }

  // What the pantry says to buy again, and what it holds now (shown beside "Add to pantry"). Both are helpers: a failure
  // to load either leaves the list itself working.
  const refreshSuggestions = useCallback(async () => {
    try {
      setSuggestions(await getGrocerySuggestions(clientTimezone()))
    } catch {
      setSuggestions([])
    }
  }, [])
  const refreshPantry = useCallback(async () => {
    try {
      const found = await getPantry()
      setPantry(new Map(found.items.map((item) => [item.name, item])))
    } catch {
      setPantry(new Map())
    }
  }, [])
  useEffect(() => {
    void refreshSuggestions()
    void refreshPantry()
  }, [refreshSuggestions, refreshPantry])

  /**
   * Ticks are saved with the list on the server (so they survive a reload and a plan edit, and the meal plan page
   * can say how many are ticked). The tick shows at once and is put back if the save fails.
   */
  async function toggleChecked(name: string): Promise<void> {
    if (!list) return
    const target = !list.sections.some((sec) => sec.items.some((i) => i.name === name && i.checked))
    const mark = (value: boolean) =>
      setList((current) =>
        current
          ? {
              ...current,
              sections: current.sections.map((sec) => ({
                ...sec,
                items: sec.items.map((i) => (i.name === name ? { ...i, checked: value } : i)),
              })),
            }
          : current,
      )
    setTickError(null)
    mark(target)
    try {
      await setItemChecked(list.id, name, target)
    } catch (err) {
      mark(!target)
      setTickError(err instanceof ApiError ? err.message : 'Could not save that tick.')
    }
  }

  async function handleAdd(
    name: string,
    quantity: number | null,
    unit: string | null,
  ): Promise<void> {
    setList(await addGroceryItem(name, quantity, unit))
    setNotFound(false)
    void refreshSuggestions()
  }

  async function handleEdit(item: GroceryListItem, changes: GroceryItemChanges): Promise<void> {
    if (!list) return
    setList(await editGroceryItem(list.id, item.name, changes))
  }

  async function handleRemove(item: GroceryListItem): Promise<void> {
    if (!list) return
    setTickError(null)
    try {
      const result = await removeGroceryItems(list.id, { itemNames: [item.name] })
      setList(result.list)
      offerUndo({ label: `Removed ${item.name}.`, items: result.removed })
      void refreshSuggestions()
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not remove that.')
    }
  }

  async function handleClearCompleted(): Promise<void> {
    if (!list) return
    setBusy(true)
    setTickError(null)
    try {
      const result = await removeGroceryItems(list.id, { checkedOnly: true })
      setList(result.list)
      setConfirmingClear(false)
      const n = result.removed.length
      offerUndo({ label: `Removed ${n} bought item${n === 1 ? '' : 's'}.`, items: result.removed })
      void refreshSuggestions()
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not remove the bought items.')
    } finally {
      setBusy(false)
    }
  }

  async function handleUndo(): Promise<void> {
    if (!list || !undo) return
    setBusy(true)
    setTickError(null)
    try {
      const restored = await restoreGroceryItems(list.id, undo.items)
      setList(restored)
      const skipped = restored.not_restored ?? []
      if (skipped.length > 0) {
        // Bought since it was removed: the pantry holds it, so the undo leaves it off the list.
        const many = skipped.length > 1
        setTickError(
          `${skipped.join(', ')} ${many ? 'are' : 'is'} already in your pantry (you bought ${many ? 'them' : 'it'}), so ${many ? 'they were' : 'it was'} not put back.`,
        )
      }
      void refreshSuggestions()
      if (undoTimer.current) clearTimeout(undoTimer.current)
      setUndo(null)
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not undo that.')
    } finally {
      setBusy(false)
    }
  }

  async function handleSuggestionAdd(name: string): Promise<void> {
    setBusy(true)
    try {
      setList(await addGroceryItem(name, null, null))
      setNotFound(false)
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not add that.')
    } finally {
      setBusy(false)
      void refreshSuggestions()
    }
  }

  async function handleDismiss(names: string[]): Promise<void> {
    setBusy(true)
    try {
      await dismissGrocerySuggestions(names)
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not save that.')
    } finally {
      setBusy(false)
      void refreshSuggestions()
    }
  }

  /** One ticked line into the pantry, through the pantry's own add path. Rejects with the pantry's reason if it refuses. */
  async function handleStock(item: GroceryListItem, draft: StockDraft): Promise<void> {
    if (!list) return
    const result = await stockGroceryItems(list.id, [toConfirmItem(item, draft)], clientTimezone())
    const outcome = result.outcomes[0]
    if (outcome?.status === 'failed') throw new Error(outcome.error ?? 'The pantry refused that.')
    setList(result.list)
    setStockMessage(null)
    void refreshPantry()
    void refreshSuggestions()
    void kept.refresh()
  }

  /** Every ticked line that can be added as it stands, in one go (after the user has confirmed the list of them). */
  async function handleStockAll(): Promise<void> {
    if (!list) return
    setBusy(true)
    setStockMessage(null)
    try {
      const items = readyToStock.map((item) =>
        toConfirmItem(item, stockPlanFor(item, pantry.get(item.name)).draft),
      )
      const result = await stockGroceryItems(list.id, items, clientTimezone())
      setList(result.list)
      setConfirmingStock(false)
      const failed = result.outcomes.filter((o) => o.status === 'failed')
      const done = result.outcomes.length - failed.length
      setStockMessage(
        `Added ${done} item${done === 1 ? '' : 's'} to the pantry, so ${done === 1 ? 'it has' : 'they have'} left the basket.${
          failed.length > 0
            ? ` ${failed.length} could not be added: ${failed.map((o) => `${o.name} (${o.error})`).join('; ')}`
            : ''
        }`,
      )
      void refreshPantry()
      void refreshSuggestions()
      void kept.refresh()
    } catch (err) {
      setTickError(err instanceof ApiError ? err.message : 'Could not add those to the pantry.')
    } finally {
      setBusy(false)
    }
  }

  const disliked = useDislikedNames(
    (list?.sections ?? []).flatMap((section) => section.items.map((item) => item.name)),
  )

  if (loading && list === null && !notFound) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6">
          <PageLoading label="Loading your grocery list…" />
        </div>
      </section>
    )
  }

  if (error) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6">
          <PageError message={error} onRetry={() => void load()} />
        </div>
      </section>
    )
  }

  if (notFound || !list || (shoppableSections(list.sections).length === 0 && !list.plan)) {
    return (
      <section className="rounded-sm bg-paper-raised p-8">
        <h1 className="text-title text-ink-900">Grocery List</h1>
        <div className="mt-6 flex flex-col gap-6">
          {kept.status?.kept && (
            <div>
              <KeptCard
                status={kept.status}
                showCook
                showRecipeToggle
                onChanged={() => {
                  void kept.refresh()
                  void load()
                }}
                onDropped={(removed) => {
                  setKeptDropNote(
                    `Dropped. ${removed.length} item${removed.length === 1 ? '' : 's'} nothing had been bought for left this list.`,
                  )
                  void kept.refresh()
                  void load()
                }}
                onCooked={(receipt) => {
                  setKeptCooked(receipt)
                  void finishKept().finally(() => {
                    void kept.refresh()
                    void load()
                  })
                }}
              />
            </div>
          )}
          {keptCooked && kept.status?.kept == null && (
            <div>
              <Ticket padding="compact">
                <CookThis recipeId="" defaultServings={1} cuisine={null} cooked={keptCooked} />
              </Ticket>
            </div>
          )}
          {keptDropNote && (
            <p className="mt-4 text-label text-steel-400" data-testid="kept-drop-note">
              {keptDropNote}
            </p>
          )}
          <GrocerySuggestions
            suggestions={suggestions}
            onAdd={(name) => void handleSuggestionAdd(name)}
            onDismiss={(names) => void handleDismiss(names)}
            busy={busy}
          />
          <AddGroceryItemForm onAdd={handleAdd} />
          <EmptyState
            illustration="list-pad"
            message="Nothing on your grocery list yet. Add what you need above, or a recommendation or meal plan will fill it in."
          />
        </div>

        <div className="mt-6" data-testid="grocery-capture">
          <GroceryCapture
            groceryListId={list?.id}
            onConfirmed={(summary) => {
              setCaptureNotice(summary)
              void load()
              void refreshPantry()
              void refreshSuggestions()
              void kept.refresh()
            }}
          />
        </div>
        {captureNotice && (
          <div className="mt-4 text-label text-ink-900" role="status" data-testid="capture-notice">
            <p>{captureNotice.text}</p>
            {captureNotice.lines.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
        )}
        {/* Outside the basket: once everything in it has gone to the pantry the basket is gone, and this stays. */}
        {stockMessage && (
          <p className="mt-4 text-label text-ink-900" role="status" data-testid="stock-message">
            {stockMessage}
          </p>
        )}

        {undo && <UndoBar undo={undo} busy={busy} onUndo={() => void handleUndo()} />}
      </section>
    )
  }

  // Ticked items leave the main list for the basket group, so the list shortens as the shopping gets done.
  const shown = shoppableSections(list.sections)
  const toBuy = shown
    .map((sec) => ({ ...sec, items: sec.items.filter((i) => !i.checked) }))
    .filter((sec) => sec.items.length > 0)
  const inBasket = shown.flatMap((sec) => sec.items.filter((i) => i.checked))
  // Ticked lines that can go into the pantry as they stand: one measure or none, and not already added.
  const readyToStock = inBasket.filter(
    (i) => !i.stocked && !stockPlanFor(i, pantry.get(i.name)).needsInput,
  )

  return (
    <section className="rounded-sm bg-paper-raised p-8">
      <h1 className="text-title text-ink-900">Grocery List</h1>

      {list.plan && (
        <PlanHeader
          plan={list.plan}
          held={loadStoredPlan('active')?.confirmed?.planId === list.plan.plan_id}
        />
      )}
      {stale && (
        <div className="mt-6" data-testid="list-stale">
          <Ticket padding="compact" className="border-signal-info">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-body-lg text-ink-900">
                {stale.cause === 'pantry'
                  ? 'Your pantry has changed since this list was made from your plan, so what to buy below may be out of date.'
                  : 'This list no longer matches your plan as it stands (a change to the plan has not been sent, or something you bought has left your pantry), so what to buy below may be out of date.'}
              </p>
              <Button onClick={() => void handleUpdateStale()} disabled={updatingStale}>
                {updatingStale ? 'Updating…' : 'Update the list'}
              </Button>
            </div>
            {staleError && <p className="mt-2 text-label text-signal-negative">{staleError}</p>}
          </Ticket>
        </div>
      )}
      {kept.status?.kept && (
        <div className="mt-6">
          <KeptCard
            status={kept.status}
            showCook
            showRecipeToggle
            onChanged={() => {
              void kept.refresh()
              void load()
            }}
            onDropped={(removed) => {
              setKeptDropNote(
                `Dropped. ${removed.length} item${removed.length === 1 ? '' : 's'} nothing had been bought for left this list.`,
              )
              void kept.refresh()
              void load()
            }}
            onCooked={(receipt) => {
              setKeptCooked(receipt)
              void finishKept().finally(() => {
                void kept.refresh()
                void load()
              })
            }}
          />
        </div>
      )}
      {keptCooked && kept.status?.kept == null && (
        <div className="mt-6">
          <Ticket padding="compact">
            <CookThis recipeId="" defaultServings={1} cuisine={null} cooked={keptCooked} />
          </Ticket>
        </div>
      )}
      {keptDropNote && (
        <p className="mt-4 text-label text-steel-400" data-testid="kept-drop-note">
          {keptDropNote}
        </p>
      )}

      {tickError && (
        <p role="alert" className="mt-4 text-label text-signal-negative">
          {tickError}
        </p>
      )}

      <div className="mt-6" data-testid="grocery-capture">
        <GroceryCapture
          groceryListId={list?.id}
          onConfirmed={(summary) => {
            setCaptureNotice(summary)
            void load()
            void refreshPantry()
            void refreshSuggestions()
            void kept.refresh()
          }}
        />
      </div>
      {captureNotice && (
        <div className="mt-4 text-label text-ink-900" role="status" data-testid="capture-notice">
          <p>{captureNotice.text}</p>
          {captureNotice.lines.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
      {/* Outside the basket: once everything in it has gone to the pantry the basket is gone, and this stays. */}
      {stockMessage && (
        <p className="mt-4 text-label text-ink-900" role="status" data-testid="stock-message">
          {stockMessage}
        </p>
      )}

      {undo && <UndoBar undo={undo} busy={busy} onUndo={() => void handleUndo()} />}

      <div className="mt-6 flex flex-col gap-6">
        <GrocerySuggestions
          suggestions={suggestions}
          onAdd={(name) => void handleSuggestionAdd(name)}
          onDismiss={(names) => void handleDismiss(names)}
          busy={busy}
        />
        <AddGroceryItemForm onAdd={handleAdd} />
      </div>

      <div className="mt-6 flex flex-col gap-6">
        {shown.length === 0 && (
          <p className="text-body-lg text-ink-600">
            {list.plan
              ? 'Nothing to buy: your pantry covers every planned day.'
              : 'Nothing on the list.'}
          </p>
        )}
        {shown.length > 0 && toBuy.length === 0 && (
          <p className="text-body-lg text-ink-600" data-testid="all-in-basket">
            Everything is in the basket.
          </p>
        )}
        {toBuy.map((section) => (
          <Ticket key={section.section}>
            <h2 className="text-heading capitalize text-ink-900">{section.section}</h2>
            <ul className="mt-2 flex flex-col divide-y divide-ink-900/10">
              {section.items.map((item) => (
                <GroceryItemRow
                  key={item.name}
                  item={item}
                  checked={false}
                  onToggle={() => void toggleChecked(item.name)}
                  onEdit={handleEdit}
                  onRemove={(removed) => void handleRemove(removed)}
                  disliked={disliked.has(item.name)}
                />
              ))}
            </ul>
          </Ticket>
        ))}

        {inBasket.length > 0 && (
          <Ticket padding="compact">
            <details data-testid="in-basket">
              <summary className="cursor-pointer text-heading text-ink-900">
                In the basket ({inBasket.length})
              </summary>
              <ul className="mt-2 flex flex-col divide-y divide-ink-900/10">
                {inBasket.map((item) => (
                  <GroceryItemRow
                    key={item.name}
                    item={item}
                    checked
                    onToggle={() => void toggleChecked(item.name)}
                    onPutBack={() => void toggleChecked(item.name)}
                    onEdit={handleEdit}
                    onRemove={(removed) => void handleRemove(removed)}
                    onStock={handleStock}
                    pantryItem={pantry.get(item.name)}
                    disliked={disliked.has(item.name)}
                  />
                ))}
              </ul>
            </details>
            {readyToStock.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="stock-all">
                {!confirmingStock ? (
                  <Button
                    variant="secondary"
                    onClick={() => setConfirmingStock(true)}
                    disabled={busy}
                  >
                    Add {readyToStock.length} bought item{readyToStock.length === 1 ? '' : 's'} to
                    the pantry
                  </Button>
                ) : (
                  <>
                    <span className="text-label text-ink-600">
                      Add to the pantry:{' '}
                      {readyToStock.map((i) => groceryLineText(i).toLowerCase()).join(', ')}? Items
                      it already holds get this added to them.
                    </span>
                    <Button
                      variant="secondary"
                      onClick={() => void handleStockAll()}
                      disabled={busy}
                    >
                      {busy ? 'Adding…' : `Yes, add ${readyToStock.length}`}
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => setConfirmingStock(false)}
                      disabled={busy}
                    >
                      Cancel
                    </Button>
                  </>
                )}
              </div>
            )}
            <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="clear-completed">
              {!confirmingClear ? (
                <Button
                  variant="secondary"
                  onClick={() => setConfirmingClear(true)}
                  disabled={busy}
                >
                  Remove bought items ({inBasket.length})
                </Button>
              ) : (
                <>
                  <span className="text-label text-ink-600">
                    Permanently remove the {inBasket.length} bought item
                    {inBasket.length === 1 ? '' : 's'} from the list? (To keep one, use Put back.)
                  </span>
                  <Button
                    variant="secondary"
                    className="border-signal-negative text-signal-negative hover:bg-signal-negative/10"
                    onClick={() => void handleClearCompleted()}
                    disabled={busy}
                  >
                    {busy ? 'Removing…' : `Yes, remove ${inBasket.length}`}
                  </Button>
                  <Button variant="ghost" onClick={() => setConfirmingClear(false)} disabled={busy}>
                    Cancel
                  </Button>
                </>
              )}
            </div>
          </Ticket>
        )}
      </div>
    </section>
  )
}

/** The way back from a removal: just under the title, so it is on screen where the removal happened. */
function UndoBar({ undo, busy, onUndo }: { undo: Undo; busy: boolean; onUndo: () => void }) {
  return (
    <div className="sticky top-16 z-10 mt-4" role="status" data-testid="undo-bar">
      <Ticket padding="compact">
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-body-lg text-ink-900">{undo.label}</p>
          <Button variant="secondary" onClick={onUndo} disabled={busy}>
            Undo
          </Button>
          <span className="text-label text-steel-400">Available for {UNDO_SECONDS} seconds.</span>
        </div>
      </Ticket>
    </div>
  )
}

/** Says the list is a meal plan's, which plan, and that the list is shared (the Profile page's own limitation). */
function PlanHeader({
  plan,
  held,
}: {
  plan: NonNullable<GroceryListType['plan']>
  /** This browser still holds the confirmed plan the list came from. */
  held: boolean
}) {
  const past = daysBetween(todayIn(clientTimezone()), plan.end_date) < 0
  return (
    <div className="mt-6" data-testid="grocery-plan-header">
      <Ticket padding="compact">
        <div className="flex flex-wrap items-center gap-3">
          <Stamp signal={past || !held ? 'info' : 'positive'}>
            {past ? 'past plan' : held ? 'meal plan' : 'previous plan'}
          </Stamp>
          <p className="text-body-lg text-ink-900">
            {held ? 'From your meal plan' : 'From a previous meal plan'},{' '}
            {formatDay(plan.start_date)} to {formatDay(plan.end_date)} ({plan.day_count} day
            {plan.day_count === 1 ? '' : 's'}).{' '}
            {held && (
              <Link to="/meal-plan" className="underline hover:text-ink-600">
                Open the plan
              </Link>
            )}
          </p>
        </div>
        <p className="mt-2 text-label text-steel-400">
          {!held
            ? 'This browser no longer has that plan, so changes to it will not reach this list. The list is still yours to use and edit. '
            : past
              ? 'The plan is over. This list stays until you confirm another plan. '
              : 'Changes to the plan update this list when you accept them; your ticks are kept. '}
          {PLAN_SHARED_LINE}
        </p>
      </Ticket>
    </div>
  )
}
