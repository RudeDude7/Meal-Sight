/**
 * Salt, pepper and oil are counted as on hand when a recipe is matched (a recipe blocked only by salt is not
 * blocked), and said, because they do run out: the recipe asks the person to check.
 */
export function CheckYouHave({ names }: { names: string[] }) {
  if (names.length === 0) return null
  return (
    <p className="text-label text-signal-info" data-testid="check-you-have">
      Check you have: {names.join(', ')}. They were counted as on hand, not seen in your pantry.
    </p>
  )
}
