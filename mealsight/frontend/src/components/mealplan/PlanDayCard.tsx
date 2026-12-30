import { useEffect, useState } from 'react'

import { CookThis } from '@/components/recommend/result/CookThis'
import { Button } from '@/components/primitives/Button'
import { Stamp } from '@/components/primitives/Stamp'
import { Ticket } from '@/components/primitives/Ticket'
import { formatDay } from '@/lib/planDates'
import { SwapPicker } from '@/components/mealplan/SwapPicker'
import { RecipeLink } from '@/components/recipe/RecipeLink'
import { CookReceipt } from '@/components/recommend/result/CookReceipt'
import { PantryNow } from '@/components/recommend/result/PantryNow'
import { SufficiencyNote } from '@/components/sufficiency/SufficiencyNote'
import { cookedSentence } from '@/lib/cookedSentence'
import type { CookedRecord } from '@/lib/planState'
import type { CookResponse } from '@/types/cook'
import type {
  LeftoverOption,
  MealPlanDay,
  PlanOption,
  PlanOptionsResponse,
  PlannedDay,
} from '@/types/mealPlan'

interface PlanDayCardProps {
  day: MealPlanDay
  /** The user has pinned this day: re-rolling the others leaves it alone. */
  locked: boolean
  /** The date has already gone by. */
  past: boolean
  /**
   * The plan is settled (confirmed, not being edited): every day reads the same, with no lock mark and none of the
   * controls that change the plan. Cooking a day stays: that is what a settled plan is for.
   */
  settled?: boolean
  /** Something is being re-planned; every action waits. */
  busy: boolean
  /** This very day is the one being swapped. */
  swapping: boolean
  /** Why the last action on this day failed (for example, no other recipe fits it). */
  error: string | null
  onToggleLock: () => void
  /** Every recipe eligible for this day (the swap picker's list). */
  loadOptions: () => Promise<PlanOptionsResponse>
  /** The user chose a recipe in the picker: it replaces this day's and the day is locked. */
  onPick: (option: PlanOption) => void
  onRemove: () => void
  onAddBack: () => void
  /** "Cook once, eat twice": the later days that may eat this one's leftovers (the server's list). */
  leftoverOptions?: LeftoverOption[]
  /** The user chose which later day eats the leftovers. */
  onChooseLeftover?: (target: number) => void
  /** Why no day is offered, when it is not. */
  leftoverReason?: string | null
  /** A leftover day: the days its leftovers could be moved to (the user's locks already applied). */
  moveOptions?: LeftoverOption[]
  moveReason?: string | null
  /** Move this leftover day's leftovers to `target`; this day is planned again. */
  onMoveLeftover?: (target: number) => void
  /** Set once the day has been cooked: the server meal it became. */
  cooked?: CookedRecord
  /** Called when the cook was logged through the existing /api/cook, with the key that makes it once-only. */
  onCooked: (response: CookResponse, rating: number | null) => void
  /** What a cook earlier in the plan did to this day, in a sentence (shown until the day is changed). */
  affectedNote?: string
  /** The same for the same planned day, wherever and however often it is submitted. */
  idempotencyKey: string
}

interface LeftoverPickerProps {
  testId: string
  heading: string
  options: LeftoverOption[]
  /** The cook the leftovers are of, named in the question asked when a planned day would be replaced. */
  cookName: string
  busy: boolean
  onChoose: (target: number) => void
}

/**
 * Which day eats the leftovers: the days the server offered (less any the user has locked), each saying what it would
 * replace. Choosing a day that already has a dish asks first. Used to add a leftover day and to move one.
 */
function LeftoverPicker({
  testId,
  heading,
  options,
  cookName,
  busy,
  onChoose,
}: LeftoverPickerProps) {
  const [replacing, setReplacing] = useState<LeftoverOption | null>(null)
  return (
    <div className="mt-2" data-testid={testId}>
      <p className="text-label text-steel-400">{heading}</p>
      {replacing ? (
        <div role="alertdialog" aria-label="Replace this day" data-testid="leftover-confirm">
          <p className="mt-2 text-body-lg text-ink-900">
            {formatDay(replacing.date)} already has {replacing.replaces}. Replace it with leftovers
            of {cookName}?
          </p>
          <div className="mt-2 flex items-center gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                const target = replacing.day_index
                setReplacing(null)
                onChoose(target)
              }}
              disabled={busy}
            >
              Replace it
            </Button>
            <Button variant="ghost" onClick={() => setReplacing(null)} disabled={busy}>
              Keep it
            </Button>
          </div>
        </div>
      ) : (
        <ul className="mt-1 flex flex-col divide-y divide-ink-900/10">
          {options.map((option) => (
            <li
              key={option.day_index}
              className="flex flex-wrap items-center justify-between gap-2 py-2"
            >
              <div>
                <p className="text-body-lg text-ink-900">{formatDay(option.date)}</p>
                <p className="text-label text-steel-400">
                  {option.replaces ? `replaces ${option.replaces}` : 'nothing planned'}
                </p>
              </div>
              <Button
                variant="secondary"
                onClick={() =>
                  option.replaces ? setReplacing(option) : onChoose(option.day_index)
                }
                disabled={busy}
              >
                Eat leftovers
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** "Uses spinach (expires Tue Dec 16), cooked Mon Dec 15": the promise the plan is making, in dates. */
function expiringLine(day: PlannedDay): string | null {
  if (day.uses_expiring_ingredient_names.length === 0) return null
  const dated = new Map(day.expiring_uses.map((use) => [use.name, use.expires_on]))
  const parts = day.uses_expiring_ingredient_names.map((name) => {
    const expires = dated.get(name)
    return expires ? `${name} (expires ${formatDay(expires)})` : name
  })
  return `Uses expiring ${parts.join(', ')} — cooked ${formatDay(day.date)}`
}

/**
 * One day of the plan, always led by its real date ("Mon Dec 15"). A planned day can be locked, swapped for
 * another recipe, or removed; an off day can be put back; a day whose recipe no longer exists says so and offers
 * the same two ways out. Only the three Button variants and the existing Stamps are used.
 */
export function PlanDayCard({
  day,
  locked,
  past,
  busy,
  swapping,
  error,
  onToggleLock,
  loadOptions,
  onPick,
  onRemove,
  onAddBack,
  leftoverOptions,
  onChooseLeftover,
  leftoverReason,
  moveOptions,
  moveReason,
  onMoveLeftover,
  settled = false,
  cooked,
  onCooked,
  affectedNote,
  idempotencyKey,
}: PlanDayCardProps) {
  const heading = formatDay(day.date)
  const [cooking, setCooking] = useState(false)
  const [picking, setPicking] = useState(false)
  const [choosingLeftover, setChoosingLeftover] = useState(false)
  const [moving, setMoving] = useState(false)
  // Leaving edit mode closes whatever was open on the card, so the settled view is the same on every day.
  useEffect(() => {
    if (!settled) return
    setPicking(false)
    setChoosingLeftover(false)
    setMoving(false)
  }, [settled])
  const picker =
    picking && !settled ? (
      <SwapPicker
        dayLabel={heading}
        load={loadOptions}
        busy={busy}
        onPick={(option) => {
          setPicking(false)
          onPick(option)
        }}
        onClose={() => setPicking(false)}
      />
    ) : null

  if (day.state === 'done') {
    return (
      <div data-testid={`day-${day.day_index}`}>
        <Ticket>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-label text-steel-400">{heading}</p>
              <h3 className="text-heading text-ink-900">
                <RecipeLink recipeId={day.recipe_id} servings={day.servings}>
                  {day.recipe_name ?? 'A cooked recipe'}
                </RecipeLink>
              </h3>
              <p className="mt-1 text-label text-steel-400">
                {day.cuisine ?? 'cuisine unknown'} · {day.servings} serving
                {day.servings === 1 ? '' : 's'}
              </p>
            </div>
            <Stamp signal="positive">cooked</Stamp>
          </div>
          <p className="mt-3 text-body-lg text-ink-600" data-testid="cooked-line">
            {cookedSentence(cooked, day.still_needed ?? [])}
          </p>
          {cooked?.receipt && cooked.replayed && (
            <div className="mt-3">
              <PantryNow deducted={cooked.receipt.deducted} />
            </div>
          )}
          {cooked?.receipt && !cooked.replayed && (
            <div className="mt-3 flex flex-col gap-3" data-testid="plan-cook-receipt">
              <CookReceipt deducted={cooked.receipt.deducted} skipped={cooked.receipt.skipped} />
            </div>
          )}
        </Ticket>
      </div>
    )
  }

  if (day.state === 'off') {
    return (
      <div data-testid={`day-${day.day_index}`}>
        <Ticket>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-heading text-steel-400">{heading}</p>
              <p className="mt-1 text-body-lg text-ink-600">Not cooking</p>
            </div>
            <div className="flex items-center gap-2">
              {past && <Stamp signal="info">past</Stamp>}
              {!settled && (
                <Button variant="ghost" onClick={onAddBack} disabled={busy}>
                  {swapping ? 'Adding…' : 'Add a meal back'}
                </Button>
              )}
            </div>
          </div>
          {error && (
            <p role="alert" className="mt-3 text-label text-signal-negative">
              {error}
            </p>
          )}
        </Ticket>
      </div>
    )
  }

  if (day.state === 'leftover') {
    return (
      <div data-testid={`day-${day.day_index}`}>
        <Ticket>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-label text-steel-400">{heading}</p>
              <h3 className="text-heading text-ink-900">
                <RecipeLink recipeId={day.recipe_id} servings={day.servings}>
                  {day.recipe_name}
                </RecipeLink>
              </h3>
              <p className="mt-1 text-label text-steel-400" data-testid="leftover-line">
                Leftovers from {formatDay(day.source_date)}: nothing to cook, nothing to buy.
              </p>
            </div>
            <Stamp signal="info">leftovers</Stamp>
          </div>
          <p className="mt-3 text-label text-steel-400">
            A plan, not a record: nothing will know if the leftovers go uneaten.
          </p>
          {!settled && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button variant="ghost" onClick={onAddBack} disabled={busy}>
                {swapping ? 'Choosing…' : 'Cook this day instead'}
              </Button>
              {onMoveLeftover && moveOptions && moveOptions.length > 0 && (
                <Button
                  variant="ghost"
                  onClick={() => setMoving((open) => !open)}
                  disabled={busy}
                  aria-expanded={moving}
                >
                  Move these leftovers
                </Button>
              )}
            </div>
          )}
          {!settled && moveReason && (
            <p className="mt-1 text-label text-steel-400" data-testid="move-reason">
              {moveReason}
            </p>
          )}
          {moving && !settled && onMoveLeftover && (
            <LeftoverPicker
              testId="leftover-move-picker"
              heading={`Which day eats these leftovers instead? ${heading} will be planned again.`}
              options={moveOptions ?? []}
              cookName={day.recipe_name}
              busy={busy}
              onChoose={(target) => {
                setMoving(false)
                onMoveLeftover(target)
              }}
            />
          )}
          {error && (
            <p role="alert" className="mt-3 text-label text-signal-negative">
              {error}
            </p>
          )}
        </Ticket>
      </div>
    )
  }

  if (day.state === 'unfilled') {
    return (
      <div data-testid={`day-${day.day_index}`}>
        <Ticket>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-heading text-steel-400">{heading}</p>
              <p className="mt-1 text-body-lg text-ink-600">{day.reason}</p>
            </div>
            <Stamp signal="negative">unfilled</Stamp>
          </div>
          {!settled && (
            <div className="mt-3 flex items-center gap-2">
              <Button variant="ghost" onClick={onRemove} disabled={busy}>
                Not cooking this day
              </Button>
            </div>
          )}
        </Ticket>
      </div>
    )
  }

  if (day.state === 'unavailable') {
    return (
      <div data-testid={`day-${day.day_index}`}>
        <Ticket>
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-label text-steel-400">{heading}</p>
              <h3 className="text-heading text-ink-900">{day.recipe_name ?? 'A saved recipe'}</h3>
            </div>
            <Stamp signal="negative">recipe removed</Stamp>
          </div>
          <p className="mt-3 text-body-lg text-ink-600">{day.reason}</p>
          {!settled && (
            <div className="mt-3 flex items-center gap-2">
              <Button
                variant="secondary"
                onClick={() => setPicking((open) => !open)}
                disabled={busy}
                aria-expanded={picking}
              >
                {swapping ? 'Swapping…' : 'Swap'}
              </Button>
              <Button variant="ghost" onClick={onRemove} disabled={busy}>
                Remove
              </Button>
            </div>
          )}
          {picker}
          {error && (
            <p role="alert" className="mt-3 text-label text-signal-negative">
              {error}
            </p>
          )}
        </Ticket>
      </div>
    )
  }

  const expiring = expiringLine(day)
  return (
    <div data-testid={`day-${day.day_index}`}>
      <Ticket>
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-label text-steel-400">{heading}</p>
            <h3 className="text-heading text-ink-900">
              <RecipeLink recipeId={day.recipe_id} servings={day.servings}>
                {day.recipe_name}
              </RecipeLink>
            </h3>
            <p className="mt-1 text-label text-steel-400">
              {day.cuisine ?? 'cuisine unknown'}
              {day.protein_type ? ` · ${day.protein_type}` : ''} · {day.servings} serving
              {day.servings === 1 ? '' : 's'}
            </p>
          </div>
          <div className="flex flex-col items-end gap-1">
            {day.can_cook ? (
              <Stamp signal="active">can cook</Stamp>
            ) : (
              <Stamp signal="negative">missing items</Stamp>
            )}
            {locked && !settled && <Stamp signal="positive">locked</Stamp>}
            {past && <Stamp signal="info">past</Stamp>}
            {day.cuisine_repeat_forced && <Stamp signal="info">cuisine repeated</Stamp>}
          </div>
        </div>

        {day.restriction_conflicts.length > 0 && (
          <p className="mt-3 text-label text-signal-negative" data-testid="restriction-conflict">
            Kept because you locked it, but it conflicts with this plan’s settings:{' '}
            {day.restriction_conflicts.join('; ')}.
          </p>
        )}

        {expiring && (
          <p className="mt-3 text-label text-signal-active" data-testid="expiring-line">
            {expiring}
          </p>
        )}

        {day.missing_ingredient_names.length > 0 && (
          <div className="mt-3">
            <p className="text-label text-ink-600">Need to buy:</p>
            <ul className="mt-1 flex flex-wrap gap-2">
              {day.missing_ingredient_names.map((name) => {
                const shared = day.shared_missing_ingredient_names.includes(name)
                return (
                  <li
                    key={name}
                    className={[
                      'rounded-sm border px-2 py-0.5 text-label',
                      shared
                        ? 'border-signal-active text-signal-active'
                        : 'border-ink-900/10 text-ink-600',
                    ].join(' ')}
                    title={shared ? 'Also needed by an earlier day this week' : undefined}
                  >
                    {name}
                    {shared ? ' ↺' : ''}
                  </li>
                )
              })}
            </ul>
          </div>
        )}

        <SufficiencyNote sufficiency={day.sufficiency} />

        {day.leftover_days && day.leftover_days.length > 0 && (
          <p className="mt-3 text-label text-signal-info" data-testid="leftover-source">
            Cook {day.servings} servings: also eaten{' '}
            {day.leftover_days.map(formatDay).join(' and ')}. Shopping and nutrition count the
            larger cook. Leftovers are only a plan.
          </p>
        )}

        {day.seen_note && (
          <p className="mt-3 text-label text-steel-400" data-testid="seen-note">
            {day.seen_note} Nothing else fit as well.
          </p>
        )}

        {day.skip_suggested && !locked && !settled && (
          <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="skip-offer">
            <span className="text-label text-signal-info">{day.skip_suggested}</span>
            <Button variant="ghost" onClick={onRemove} disabled={busy}>
              Skip this day
            </Button>
          </div>
        )}

        {affectedNote && (
          <p className="mt-3 text-label text-signal-info" data-testid="affected-note">
            {affectedNote}
          </p>
        )}

        {cooking && (
          <div className="mt-3" data-testid="cook-form">
            {day.missing_ingredient_names.length > 0 && (
              <p className="mb-2 text-label text-signal-active" data-testid="cook-missing-warning">
                {`This day is missing ${day.missing_ingredient_names.length} ${day.missing_ingredient_names.length === 1 ? 'item' : 'items'} (${day.missing_ingredient_names.join(', ')}). The pantry does not hold ${day.missing_ingredient_names.length === 1 ? 'it' : 'them'}, so cooking logs the meal and takes off only what the pantry has. What is missing stays on your shopping list.`}
              </p>
            )}
            <CookThis
              recipeId={day.recipe_id}
              defaultServings={day.servings}
              cuisine={day.cuisine}
              idempotencyKey={idempotencyKey}
              onCooked={onCooked}
            />
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-1">
          <Button variant="secondary" onClick={() => setCooking((open) => !open)} disabled={busy}>
            {cooking ? 'Not now' : 'Cook'}
          </Button>
          {!settled && (
            <>
              <Button variant="ghost" onClick={onToggleLock} disabled={busy} aria-pressed={locked}>
                {locked ? 'Unlock' : 'Lock'}
              </Button>
              <Button
                variant="ghost"
                onClick={() => setPicking((open) => !open)}
                disabled={busy}
                aria-expanded={picking}
              >
                {swapping ? 'Swapping…' : 'Swap'}
              </Button>
              <Button variant="ghost" onClick={onRemove} disabled={busy}>
                Remove
              </Button>
              {onChooseLeftover && leftoverOptions && leftoverOptions.length > 0 && (
                <Button
                  variant="ghost"
                  onClick={() => setChoosingLeftover((open) => !open)}
                  disabled={busy}
                  aria-expanded={choosingLeftover}
                >
                  {day.leftover_days && day.leftover_days.length > 0
                    ? 'Add another leftover day'
                    : 'Cook once, eat twice'}
                </Button>
              )}
            </>
          )}
        </div>
        {leftoverReason && !settled && (
          <p className="mt-1 text-label text-steel-400">{leftoverReason}</p>
        )}
        {choosingLeftover && !settled && onChooseLeftover && (
          <LeftoverPicker
            testId="leftover-picker"
            heading={
              day.leftover_days && day.leftover_days.length > 0
                ? 'Which other day also eats the leftovers? It cooks nothing that day.'
                : 'Which day eats the leftovers? It cooks nothing that day.'
            }
            options={leftoverOptions ?? []}
            cookName={day.recipe_name}
            busy={busy}
            onChoose={(target) => {
              setChoosingLeftover(false)
              onChooseLeftover(target)
            }}
          />
        )}
        {picker}
        {error && (
          <p role="alert" className="mt-2 text-label text-signal-negative">
            {error}
          </p>
        )}
      </Ticket>
    </div>
  )
}
