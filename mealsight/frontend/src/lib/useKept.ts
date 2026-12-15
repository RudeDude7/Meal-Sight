import { useCallback, useEffect, useState } from 'react'

import { getKept } from '@/api/kept'
import type { KeptStatus } from '@/types/kept'

/**
 * The kept recommendation and how close the pantry is to it. Read when the page opens and again whenever the caller
 * says something that could change it happened (stocked an item, cooked). Failing to load is not an error the page
 * has to explain: the commitment simply is not shown.
 */
export function useKept(): {
  status: KeptStatus | null
  loaded: boolean
  refresh: () => Promise<void>
} {
  const [status, setStatus] = useState<KeptStatus | null>(null)
  const [loaded, setLoaded] = useState(false)
  const refresh = useCallback(async () => {
    try {
      setStatus(await getKept())
    } catch {
      setStatus(null)
    } finally {
      setLoaded(true)
    }
  }, [])
  useEffect(() => {
    void refresh()
  }, [refresh])
  return { status, loaded, refresh }
}
