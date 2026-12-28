/**
 * Says, above a recipe's steps, that the method was written for the recipe's own serving count. The quantities scale
 * with the servings and the prose does not ("make four craters... crack one egg into each" stays four craters at one
 * serving), and rewriting the steps would need a model call per recipe, so the page says so instead. Nothing is said
 * when the servings are the recipe's own.
 */
export function MethodNote({
  base,
  cooking,
}: {
  base: number | null | undefined
  cooking: number | null | undefined
}) {
  if (!base || !cooking || base === cooking) return null
  return (
    <p className="mt-1 text-label text-steel-400" data-testid="method-note">
      The method is written for {base} serving{base === 1 ? '' : 's'}. The amounts above are for{' '}
      {cooking}; any number in the steps (how many of something to make, or how much goes in) is for{' '}
      {base}.
    </p>
  )
}
