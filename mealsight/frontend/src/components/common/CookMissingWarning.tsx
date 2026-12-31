/**
 * Said BEFORE the Cook button, wherever a meal is cooked that the pantry cannot fully supply (a plan day, a recipe
 * opened from a result that was not cookable): what is missing, and that cooking logs the meal and takes off only
 * what the pantry has. One component, so every place says it the same way.
 */
export function CookMissingWarning({
  names,
  subject,
  note,
}: {
  names: string[]
  /** What is being cooked, as a noun: "day" or "recipe". */
  subject: string
  /** What happens to the missing items afterwards, when that is known here (a plan keeps them on its list). */
  note?: string
}) {
  if (names.length === 0) return null
  const count = names.length
  return (
    <p className="mb-2 text-label text-signal-active" data-testid="cook-missing-warning">
      {`This ${subject} is missing ${count} ${count === 1 ? 'item' : 'items'} (${names.join(', ')}). The pantry does not hold ${count === 1 ? 'it' : 'them'}, so cooking logs the meal and takes off only what the pantry has.`}
      {note ? ` ${note}` : ''}
    </p>
  )
}
