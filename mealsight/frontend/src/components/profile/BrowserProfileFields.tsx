import { Button } from '@/components/primitives/Button'
import { Well } from '@/components/primitives/Well'
import { CUISINE_OPTIONS, RESTRICTION_OPTIONS } from '@/lib/browserProfile'
import { usePersistedState } from '@/lib/usePersistedState'
import type { BrowserProfile } from '@/lib/browserProfile'

/** The same fields in the first-visit flow and on the Profile page, so there is one definition of the form. Every
 *  field is optional; each only appears here because the backend actually reads it. */

export interface FieldsProps {
  value: BrowserProfile
  onChange: (next: BrowserProfile) => void
}

const PROTEINS = [
  'chicken',
  'beef',
  'pork',
  'lamb',
  'turkey',
  'fish',
  'salmon',
  'shrimp',
  'tofu',
  'egg',
]

const INPUT_CLASS =
  'rounded-sm border border-ink-900/10 bg-paper-raised px-3 py-2 text-body-lg text-ink-900'

function toggle(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item]
}

export function DietFields({ value, onChange }: FieldsProps) {
  // A half-typed disliked ingredient is kept (this tab) if the page is left, like the rest of the Profile draft.
  const [draft, setDraft] = usePersistedState<string>(
    'mealsight.profile.dislike.draft.v1',
    'session',
    '',
    (v) => (typeof v === 'string' ? v : null),
  )

  function addDislike(): void {
    const item = draft.trim()
    if (!item) return
    if (!value.disliked_ingredients.some((d) => d.toLowerCase() === item.toLowerCase())) {
      onChange({ ...value, disliked_ingredients: [...value.disliked_ingredients, item] })
    }
    setDraft('')
  }

  return (
    <div className="flex flex-col gap-6">
      <fieldset>
        <legend className="text-heading text-ink-900">Dietary restrictions</legend>
        <p className="mt-1 text-label text-steel-400">
          Recipes that break these are never recommended. Low-carb, keto, low-sodium, low-fat and
          paleo are not listed because they cannot be checked reliably.
        </p>
        <Well className="mt-3 grid gap-2 p-3 sm:grid-cols-2">
          {RESTRICTION_OPTIONS.map((option) => (
            <label key={option.value} className="flex items-center gap-2 text-body-lg text-ink-900">
              <input
                type="checkbox"
                checked={value.dietary_restrictions.includes(option.value)}
                onChange={() =>
                  onChange({
                    ...value,
                    dietary_restrictions: toggle(value.dietary_restrictions, option.value),
                  })
                }
              />
              {option.dot ? (
                <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${option.dot}`} />
              ) : null}
              {option.label}
            </label>
          ))}
        </Well>
      </fieldset>

      <div>
        <h3 className="text-heading text-ink-900">Ingredients you dislike</h3>
        <p className="mt-1 text-label text-steel-400">
          Recipes containing these are left out when anything else is cookable.
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          {value.disliked_ingredients.map((item) => (
            <span
              key={item}
              className="flex items-center gap-2 rounded-sm border border-ink-900/10 bg-paper-1 px-3 py-1 text-body-lg text-ink-900"
            >
              {item}
              <button
                type="button"
                aria-label={`Remove ${item}`}
                className="text-steel-400 hover:text-signal-negative"
                onClick={() =>
                  onChange({
                    ...value,
                    disliked_ingredients: value.disliked_ingredients.filter((d) => d !== item),
                  })
                }
              >
                ×
              </button>
            </span>
          ))}
        </div>
        <Well className="mt-3 flex items-center gap-2 p-2">
          <input
            type="text"
            value={draft}
            maxLength={60}
            aria-label="Add a disliked ingredient"
            placeholder="Add an ingredient"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault()
                addDislike()
              }
            }}
            className="flex-1 bg-transparent px-2 py-1 text-body-lg text-ink-900 placeholder:text-steel-400 focus:outline-none"
          />
          <Button variant="secondary" onClick={addDislike} disabled={!draft.trim()}>
            Add
          </Button>
        </Well>
      </div>
    </div>
  )
}

function numberOrNull(raw: string): number | null {
  if (raw.trim() === '') return null
  const n = Number(raw)
  return Number.isFinite(n) ? n : null
}

export function CookingFields({ value, onChange }: FieldsProps) {
  return (
    <Well className="flex flex-wrap items-end gap-4 p-4">
      <label className="flex flex-col gap-1">
        <span className="text-label text-ink-600">People you usually cook for</span>
        <input
          type="number"
          min={1}
          max={12}
          value={value.household_size ?? ''}
          placeholder="1"
          onChange={(event) =>
            onChange({ ...value, household_size: numberOrNull(event.target.value) })
          }
          className={`w-20 ${INPUT_CLASS}`}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-label text-ink-600">Usual time you have to cook (min)</span>
        <input
          type="number"
          min={5}
          max={480}
          value={value.preferred_cook_time_minutes ?? ''}
          placeholder="30"
          onChange={(event) =>
            onChange({ ...value, preferred_cook_time_minutes: numberOrNull(event.target.value) })
          }
          className={`w-24 ${INPUT_CLASS}`}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-label text-ink-600">Protein you tend to prefer</span>
        <select
          value={value.protein_preference ?? ''}
          onChange={(event) =>
            onChange({ ...value, protein_preference: event.target.value || null })
          }
          className={INPUT_CLASS}
        >
          <option value="">No preference</option>
          {PROTEINS.map((protein) => (
            <option key={protein} value={protein}>
              {protein}
            </option>
          ))}
        </select>
      </label>
    </Well>
  )
}

export function CuisineFields({ value, onChange }: FieldsProps) {
  return (
    <fieldset>
      <legend className="text-heading text-ink-900">Favourite cuisines</legend>
      <p className="mt-1 text-label text-steel-400">
        A mild nudge, not a rule: meals you cook and rate count for more.
      </p>
      <Well className="mt-3 grid grid-cols-2 gap-2 p-3 sm:grid-cols-3">
        {CUISINE_OPTIONS.map((cuisine) => (
          <label key={cuisine} className="flex items-center gap-2 text-body-lg text-ink-900">
            <input
              type="checkbox"
              checked={value.favourite_cuisines.includes(cuisine)}
              onChange={() =>
                onChange({
                  ...value,
                  favourite_cuisines: toggle(value.favourite_cuisines, cuisine),
                })
              }
            />
            {cuisine}
          </label>
        ))}
      </Well>
    </fieldset>
  )
}
