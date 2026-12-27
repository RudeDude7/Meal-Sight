/** The path of the recipe page for a recipe id, optionally at a serving count. */
export function recipePath(recipeId: string, servings?: number | null): string {
  const base = `/recipe/${encodeURIComponent(recipeId)}`
  return servings ? `${base}?servings=${servings}` : base
}
