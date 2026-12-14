import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { RESTRICTION_OPTIONS, type BrowserProfile } from '@/lib/browserProfile'
import { profileSources, type PlanSettings } from '@/lib/planSettings'
import type { Relaxation } from '@/types/mealPlan'

interface PlanSettingsFormProps {
  settings: PlanSettings
  onChange: (next: PlanSettings) => void
  profile: BrowserProfile
  /** Puts the profile's own values back (this plan's overrides are forgotten). */
  onResetToProfile: () => void
  onGenerate: () => void
  disabled?: boolean
  /** Whether a plan already exists, so the button can say it will replace it. */
  hasPlan: boolean
  error: string | null
  /** After a refused plan: single changes that would give one (each was tried). */
  relaxations?: Relaxation[]
  onRelax?: (relaxation: Relaxation) => void
}

const FIELD =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

const toggle = (list: string[], item: string): string[] =>
  list.includes(item) ? list.filter((x) => x !== item) : [...list, item]

/**
 * The plan's settings. The first time, everything the profile knows is already filled in (restrictions,
 * dislikes, household size), and each value says where it came from: "from your profile", or "this plan only"
 * once it has been changed here. Changing them here changes THIS plan only: the saved profile is never written
 * from this form, so planning for guests this week does not mean editing the profile and then undoing it.
 */
export function PlanSettingsForm({
  settings,
  onChange,
  profile,
  onResetToProfile,
  onGenerate,
  disabled,
  hasPlan,
  error,
  relaxations = [],
  onRelax,
}: PlanSettingsFormProps) {
  const sources = profileSources(settings, profile)
  const set = (patch: Partial<PlanSettings>): void => onChange({ ...settings, ...patch })
  const hasProfile =
    profile.dietary_restrictions.length > 0 ||
    profile.disliked_ingredients.length > 0 ||
    profile.household_size !== null

  return (
    <Well className="flex flex-col gap-5 p-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Days</span>
          <input
            type="number"
            min={1}
            max={14}
            value={settings.days}
            onChange={(event) => set({ days: event.target.value })}
            disabled={disabled}
            className={`w-16 ${FIELD}`}
            aria-label="Days"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Start date</span>
          <input
            type="date"
            value={settings.startDate}
            onChange={(event) => set({ startDate: event.target.value })}
            disabled={disabled}
            className={FIELD}
            aria-label="Start date"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Servings</span>
          <input
            type="number"
            min={1}
            value={settings.servings}
            onChange={(event) => set({ servings: event.target.value })}
            disabled={disabled}
            className={`w-16 ${FIELD}`}
            aria-label="Servings"
          />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-label text-ink-600">Max cook time (min)</span>
          <input
            type="number"
            min={1}
            placeholder="optional"
            value={settings.maxCookTime}
            onChange={(event) => set({ maxCookTime: event.target.value })}
            disabled={disabled}
            className={`w-32 ${FIELD}`}
            aria-label="Max cook time"
          />
        </label>
      </div>
      {sources.servingsFromProfile && (
        <p className="-mt-3 text-label text-steel-400" data-testid="servings-source">
          Servings filled in from your profile (household of {settings.servings}).
        </p>
      )}

      <fieldset>
        <legend className="text-heading text-ink-900">Dietary restrictions</legend>
        <p className="mt-1 text-label text-steel-400">
          Recipes that break these are never planned.
          {hasProfile
            ? ' Changing them here changes this plan only, not your saved profile.'
            : ' Set them once on the Profile page and they will be filled in here.'}
        </p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {RESTRICTION_OPTIONS.map((option) => {
            const on = settings.restrictions.includes(option.value)
            const fromProfile = profile.dietary_restrictions.includes(option.value)
            return (
              <label
                key={option.value}
                className="flex items-center gap-2 text-body-lg text-ink-900"
              >
                <input
                  type="checkbox"
                  checked={on}
                  disabled={disabled}
                  onChange={() =>
                    set({ restrictions: toggle(settings.restrictions, option.value) })
                  }
                  aria-label={`Restriction: ${option.label}`}
                />
                {option.dot ? (
                  <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${option.dot}`} />
                ) : null}
                {option.label}
                {on && fromProfile && (
                  <span className="text-label text-steel-400" data-testid="source-profile">
                    from your profile
                  </span>
                )}
                {on && !fromProfile && (
                  <span className="text-label text-signal-info" data-testid="source-plan-only">
                    this plan only
                  </span>
                )}
                {!on && fromProfile && (
                  <span className="text-label text-signal-info" data-testid="source-dropped">
                    off for this plan
                  </span>
                )}
              </label>
            )
          })}
        </div>
      </fieldset>

      {profile.disliked_ingredients.length > 0 && (
        <fieldset>
          <legend className="text-heading text-ink-900">Dislikes from your profile</legend>
          <p className="mt-1 text-label text-steel-400">
            Recipes with these are skipped while enough others remain. Untick one to allow it this
            week.
          </p>
          <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
            {profile.disliked_ingredients.map((item) => (
              <label key={item} className="flex items-center gap-2 text-body-lg text-ink-900">
                <input
                  type="checkbox"
                  checked={settings.dislikes.includes(item)}
                  disabled={disabled}
                  onChange={() => set({ dislikes: toggle(settings.dislikes, item) })}
                  aria-label={`Dislike: ${item}`}
                />
                {item}
              </label>
            ))}
          </div>
        </fieldset>
      )}

      <label className="flex flex-col gap-1">
        <span className="text-label text-ink-600">
          Avoid ingredients (this plan only, never planned)
        </span>
        <input
          type="text"
          placeholder="e.g. peanuts, shellfish"
          value={settings.avoidText}
          onChange={(event) => set({ avoidText: event.target.value })}
          disabled={disabled}
          className={`w-full max-w-md ${FIELD}`}
          aria-label="Avoid ingredients"
        />
      </label>

      <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={onGenerate} disabled={disabled}>
          {disabled ? 'Planning…' : hasPlan ? 'Start a new plan' : 'Generate plan'}
        </Button>
        {sources.overridden && (
          <Button variant="ghost" onClick={onResetToProfile} disabled={disabled}>
            Reset to my profile
          </Button>
        )}
        {hasPlan && (
          <span className="text-label text-steel-400">
            A new plan replaces this one and forgets its locks. Changed settings also apply the next
            time you swap a day or re-roll.
          </span>
        )}
      </div>
      {error && (
        <p role="alert" className="text-label text-signal-negative">
          {error}
        </p>
      )}
      {error && relaxations.length > 0 && onRelax && (
        <ul className="flex flex-col gap-2" data-testid="relaxations">
          {relaxations.map((r) => (
            <li key={`${r.kind}:${r.value ?? ''}`} className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" onClick={() => onRelax(r)} disabled={disabled}>
                {r.change}
              </Button>
              <span className="text-label text-steel-400">
                would fill {r.fills_days >= r.of_days ? 'all' : `${r.fills_days} of`} {r.of_days}
                {r.fills_days >= r.of_days ? ' days' : ''}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Well>
  )
}
