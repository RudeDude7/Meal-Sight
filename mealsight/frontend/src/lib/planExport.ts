import { formatDay } from '@/lib/planDates'
import type { MealPlanDay, MealPlanResult } from '@/types/mealPlan'
import type { GroceryListItem } from '@/types/pantry'

/**
 * The plan as plain text, for pasting into a note or a message: one line per day, with the same real dates the
 * page shows. No library: this is just strings, so it can be read, tested and copied anywhere.
 */
function dayLine(day: MealPlanDay): string {
  const when = formatDay(day.date)
  switch (day.state) {
    case 'planned': {
      const extra = day.leftover_days && day.leftover_days.length > 0
      const eats = extra
        ? ` (cook ${day.servings}, also eaten ${day.leftover_days?.map(formatDay).join(' and ')})`
        : ''
      return `${when}: ${day.recipe_name}${eats}${day.can_cook ? '' : ' — needs shopping'}`
    }
    case 'leftover':
      return `${when}: leftovers of ${day.recipe_name} (cooked ${formatDay(day.source_date)})`
    case 'done':
      return `${when}: ${day.recipe_name ?? 'cooked'} — cooked`
    case 'off':
      return `${when}: not cooking`
    case 'unfilled':
      return `${when}: nothing fits`
    case 'unavailable':
      return `${when}: ${day.recipe_name ?? 'a saved recipe'} — recipe removed`
  }
}

export function planAsText(plan: MealPlanResult): string {
  return ['Meal plan', ...plan.days.map(dayLine)].join('\n')
}

function itemLine(item: GroceryListItem, checked: boolean): string {
  const quantity = item.quantities
    .filter((q) => q.quantity !== null)
    .map((q) => `${q.quantity}${q.unit ? ` ${q.unit}` : ''}`)
    .join(' + ')
  return `${checked ? '[x]' : '[ ]'} ${item.name}${quantity ? ` — ${quantity}` : ''}`
}

/** The shopping list grouped by store section, with the ticks as they stand: "[ ] milk — 1 l". */
export function groceryAsText(plan: MealPlanResult, checked: string[]): string {
  const sections = plan.grocery_list?.sections ?? []
  if (sections.every((s) => s.items.length === 0)) return 'Shopping list\nNothing to buy.'
  const blocks = sections
    .filter((s) => s.items.length > 0)
    .map((s) =>
      [s.section.toUpperCase(), ...s.items.map((i) => itemLine(i, checked.includes(i.name)))].join(
        '\n',
      ),
    )
  return ['Shopping list', ...blocks].join('\n\n')
}

/**
 * Copies text with the browser's clipboard API; where that is unavailable or refused (an insecure origin, an old
 * browser) it falls back to selecting a hidden textarea. Resolves true when something was copied.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    // fall through to the selection fallback
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.opacity = '0'
    document.body.append(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}
