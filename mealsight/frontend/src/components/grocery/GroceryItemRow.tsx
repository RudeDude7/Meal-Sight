import { groceryLineText } from '@/lib/groceryText'
import { formatDay } from '@/lib/planDates'
import type { GroceryListItem } from '@/types/pantry'

interface GroceryItemRowProps {
  item: GroceryListItem
  checked: boolean
  onToggle: () => void
}

export function GroceryItemRow({ item, checked, onToggle }: GroceryItemRowProps) {
  const text = groceryLineText(item)

  return (
    <li className="flex items-start gap-3 py-2">
      <input
        type="checkbox"
        checked={checked}
        onChange={onToggle}
        className="mt-1 h-4 w-4 shrink-0 accent-signal-active"
        aria-label={`Checked off: ${item.name}`}
      />
      <div className="flex-1">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <span
            className={[
              'text-body-lg',
              checked ? 'text-steel-400 line-through' : 'text-ink-900',
            ].join(' ')}
          >
            {text}
          </span>
          <span className="text-label text-steel-400">{item.importance}</span>
        </div>
        {item.needed_on && item.needed_on.length > 0 ? (
          <p className="text-label text-steel-400" data-testid="needed-on">
            {item.needed_on.map(formatDay).join(' · ')}
            {item.needed_for.length > 0 ? ` — for ${item.needed_for.join(', ')}` : ''}
          </p>
        ) : (
          item.needed_for.length > 0 && (
            <p className="text-label text-steel-400">for {item.needed_for.join(', ')}</p>
          )
        )}
        {/* The backend's own real verify_note copy — never rewritten here. */}
        {item.is_staple && item.verify_note && (
          <p className="text-label text-signal-info">{item.verify_note}</p>
        )}
        {item.covered_note && <p className="text-label text-signal-info">{item.covered_note}</p>}
      </div>
    </li>
  )
}
