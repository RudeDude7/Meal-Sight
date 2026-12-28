import { useEffect, useState } from 'react'

import { planImpactOf } from '@/lib/planImpact'

/**
 * The plan impact of removing `ids`, asked while a confirm for it is open. `checking` is true until the answer is
 * in, so the confirm button can wait for it: the point is that the information comes before the decision.
 */
export function usePlanImpact(
  open: boolean,
  ids: number[],
  what: string,
): { checking: boolean; lines: string[] } {
  const [state, setState] = useState<{ checking: boolean; lines: string[] }>({
    checking: false,
    lines: [],
  })
  const key = ids.join(',')
  useEffect(() => {
    if (!open) {
      setState({ checking: false, lines: [] })
      return
    }
    let live = true
    setState({ checking: true, lines: [] })
    void planImpactOf(key ? key.split(',').map(Number) : [], what).then((lines) => {
      if (live) setState({ checking: false, lines })
    })
    return () => {
      live = false
    }
  }, [open, key, what])
  return state
}
