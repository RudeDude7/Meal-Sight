import { useEffect, useMemo, useState } from 'react'

import { checkDislikes } from '@/api/profile'
import { useBrowserProfile } from '@/lib/browserProfileContext'

/** What every shopping list says beside an ingredient the user has marked as a dislike (the same words the server uses). */
export const DISLIKE_NOTE = 'you have this marked as a dislike'

/**
 * Which of these ingredient names are on the user's dislike list: the saved profile's and this browser's, matched by
 * the server with the rule that keeps dislikes out of ranking. The line stays on the list (the recipe calls for it);
 * this only lets the list say so. Until the answer arrives, or if it cannot be had, nothing is marked.
 */
export function useDislikedNames(names: string[]): Set<string> {
  const { profile } = useBrowserProfile()
  const extra = profile.disliked_ingredients
  const key = JSON.stringify([[...new Set(names)].sort(), extra])
  const [disliked, setDisliked] = useState<Set<string>>(new Set())

  useEffect(() => {
    const unique = [...new Set(names)]
    if (unique.length === 0) {
      setDisliked(new Set())
      return
    }
    const controller = new AbortController()
    void (async () => {
      try {
        const result = await checkDislikes(unique, extra, controller.signal)
        setDisliked(new Set(result.disliked))
      } catch {
        // an offer, not the page: if it cannot be had, nothing is marked
      }
    })()
    return () => controller.abort()
    // `key` stands for names and extra: the arrays are new on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  return useMemo(() => disliked, [disliked])
}
