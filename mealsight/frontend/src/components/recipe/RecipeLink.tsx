import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { recipePath } from '@/lib/recipePath'

/** A link to the recipe page. With no recipe id there is nothing to open, so the children are shown as plain text. */
export function RecipeLink({
  recipeId,
  servings,
  children,
}: {
  recipeId: string | null | undefined
  servings?: number | null
  children: ReactNode
}) {
  if (!recipeId) return <>{children}</>
  return (
    <Link
      to={recipePath(recipeId, servings)}
      className="underline decoration-ink-900/30 hover:decoration-ink-900"
    >
      {children}
    </Link>
  )
}
